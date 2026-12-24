from __future__ import annotations

import dataclasses
import json
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from google.oauth2 import credentials as oauth2_credentials
from google.oauth2 import service_account
from googleapiclient.discovery import build  # type: ignore[import-untyped,unused-ignore]

from .config import SkipperConfig
from .logger import alert, logf, warn
from .mode import SkipperMode, mode_from_env
from .retry import execute_read
from .testid import normalize_test_id

_SHEETS_SCOPE = "https://www.googleapis.com/auth/spreadsheets"
_SHEETS_READONLY_SCOPE = "https://www.googleapis.com/auth/spreadsheets.readonly"


@dataclasses.dataclass
class TestEntry:
    test_id: str
    disabled_until: datetime | None  # None = no date → test is enabled
    notes: str = ""
    row: int = 0  # 0-based sheet row index (header is row 0)
    owner: str = ""
    issue: str = ""
    reason: str = ""


@dataclasses.dataclass
class SheetFetchResult:
    sheet_name: str
    sheet_id: int
    header: list[str]
    entries: list[TestEntry]


@dataclasses.dataclass
class FetchAllResult:
    primary: SheetFetchResult
    entries: list[TestEntry]  # merged from primary + reference sheets
    service: Any  # googleapiclient Resource — reused by SheetsWriter


class SheetsClient:
    def __init__(self, config: SkipperConfig, writable: bool | None = None) -> None:
        """``writable=None`` follows SKIPPER_MODE: write scope only in sync mode."""
        self._config = config
        self._writable = mode_from_env() is SkipperMode.SYNC if writable is None else writable

    @property
    def scope(self) -> str:
        return _SHEETS_SCOPE if self._writable else _SHEETS_READONLY_SCOPE

    def _credentials(self) -> Any:
        # A pre-issued token (e.g. GitHub OIDC + Workload Identity Federation) replaces the
        # service-account key; its scope is whatever the token was issued with.
        token = os.getenv("SKIPPER_ACCESS_TOKEN")
        if token:
            return oauth2_credentials.Credentials(token=token)  # type: ignore[no-untyped-call]
        info = json.loads(self._config.credentials.resolve())
        return service_account.Credentials.from_service_account_info(info, scopes=[self.scope])  # type: ignore[no-untyped-call]

    def fetch_all(self) -> FetchAllResult:
        creds = self._credentials()
        svc = build("sheets", "v4", credentials=creds, cache_discovery=False)

        spreadsheet = execute_read(
            svc.spreadsheets().get(spreadsheetId=self._config.spreadsheet_id)
        )

        primary_name = self._config.sheet_name
        if not primary_name:
            sheets = spreadsheet.get("sheets", [])
            primary_name = sheets[0]["properties"]["title"] if sheets else ""

        primary = self._fetch_sheet(svc, primary_name, spreadsheet)

        merged = _merge_entries([], primary.entries)

        for ref_name in self._config.reference_sheets:
            try:
                ref = self._fetch_sheet(svc, ref_name, spreadsheet)
                merged = _merge_entries(merged, ref.entries)
            except Exception as exc:
                warn(f"cannot fetch reference sheet {ref_name!r}: {exc}")

        return FetchAllResult(primary=primary, entries=merged, service=svc)

    def _fetch_sheet(
        self,
        svc: Any,
        sheet_name: str,
        spreadsheet: dict[str, Any],
    ) -> SheetFetchResult:
        resp = execute_read(
            svc.spreadsheets()
            .values()
            .get(spreadsheetId=self._config.spreadsheet_id, range=sheet_name)
        )
        values: list[list[Any]] = resp.get("values", [])

        if not values:
            return SheetFetchResult(
                sheet_name=sheet_name,
                sheet_id=_sheet_id_by_name(spreadsheet, sheet_name),
                header=[],
                entries=[],
            )

        header = [str(v) for v in values[0]]
        test_id_idx = _index_of(header, self._config.test_id_column)
        disabled_until_idx = _index_of(header, self._config.disabled_until_column)
        notes_idx = _index_of(header, "notes")
        names = [name.strip() for name in header]
        optional = {
            "owner": _index_of(names, self._config.owner_column),
            "issue": _index_of(names, self._config.issue_column),
            "reason": _index_of(names, self._config.reason_column),
        }

        if test_id_idx < 0:
            raise ValueError(
                f"column {self._config.test_id_column!r} not found in sheet {sheet_name!r}"
            )

        entries: list[TestEntry] = []
        for i, row in enumerate(values[1:]):
            if test_id_idx >= len(row):
                continue
            test_id = str(row[test_id_idx]).strip()
            if not test_id:
                continue

            disabled_until: datetime | None = None
            if disabled_until_idx >= 0 and disabled_until_idx < len(row):
                raw = str(row[disabled_until_idx]).strip()
                if raw:
                    row_num = i + 2  # +1 for header, +1 for 1-based
                    try:
                        disabled_until = _parse_date(raw, row_num)
                    except ValueError as exc:
                        # Keep the row (enabled) so sync does not re-add it; never poison the load.
                        alert(
                            f"sheet {sheet_name!r}: {exc} The test {test_id!r} is not quarantined."
                        )

            notes = ""
            if notes_idx >= 0 and notes_idx < len(row):
                notes = str(row[notes_idx])

            extra = {
                field: str(row[idx]).strip() if 0 <= idx < len(row) else ""
                for field, idx in optional.items()
            }
            entries.append(
                TestEntry(
                    test_id=test_id,
                    disabled_until=disabled_until,
                    notes=notes,
                    row=i + 1,
                    **extra,
                )
            )

        logf("fetched %d entries from sheet %r", len(entries), sheet_name)
        return SheetFetchResult(
            sheet_name=sheet_name,
            sheet_id=_sheet_id_by_name(spreadsheet, sheet_name),
            header=header,
            entries=entries,
        )


def _merge_entries(existing: list[TestEntry], incoming: list[TestEntry]) -> list[TestEntry]:
    """Merge incoming entries, keeping the most restrictive (latest) disabledUntil."""
    idx: dict[str, int] = {}
    result = list(existing)
    for i, e in enumerate(result):
        idx[normalize_test_id(e.test_id)] = i

    for e in incoming:
        nid = normalize_test_id(e.test_id)
        if nid in idx:
            current = result[idx[nid]].disabled_until
            if _more_restrictive(e.disabled_until, current):
                # The description follows the date that wins.
                result[idx[nid]] = dataclasses.replace(
                    result[idx[nid]],
                    disabled_until=e.disabled_until,
                    owner=e.owner,
                    issue=e.issue,
                    reason=e.reason,
                )
        else:
            idx[nid] = len(result)
            result.append(e)

    return result


def _more_restrictive(candidate: datetime | None, current: datetime | None) -> bool:
    if candidate is None:
        return False
    if current is None:
        return True
    return candidate > current


_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _parse_date(s: str, row_num: int = 0) -> datetime | None:
    """Parse a disabledUntil date string.

    Accepts only YYYY-MM-DD (strict, padded). Returns UTC midnight of the
    following day — the test stays disabled through the full calendar day in UTC.
    Raises ValueError on non-empty strings that don't match the expected format.
    """
    if not s or not s.strip():
        return None
    raw = s.strip()
    if not _DATE_RE.match(raw):
        loc = f"row {row_num}: " if row_num else ""
        raise ValueError(f"[skipper] {loc}invalid disabledUntil {raw!r}. Use YYYY-MM-DD.")
    d = datetime.strptime(raw, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    # Disabled through end of that calendar day UTC (re-enables at midnight of next day).
    return d + timedelta(days=1)


def _index_of(header: list[str], col: str) -> int:
    try:
        return header.index(col)
    except ValueError:
        return -1


def _sheet_id_by_name(spreadsheet: dict[str, Any], name: str) -> int:
    for s in spreadsheet.get("sheets", []):
        if s["properties"]["title"] == name:
            return int(s["properties"]["sheetId"])
    return 0
