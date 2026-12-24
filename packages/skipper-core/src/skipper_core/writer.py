from __future__ import annotations

import os
from typing import Any

from .client import SheetsClient, TestEntry, _index_of
from .config import SkipperConfig
from .logger import logf, warn
from .testid import normalize_test_id


class SheetsWriter:
    """Reconciles a Google Spreadsheet with a set of discovered test IDs.

    Sync behaviour:
    - Rows whose test ID is no longer discovered (and belong to the same files
      as the current sync) are deleted.
    - Newly discovered test IDs are appended with an empty disabledUntil.
    """

    def __init__(self, config: SkipperConfig) -> None:
        self._config = config
        self._client = SheetsClient(config, writable=True)

    def sync(self, discovered_ids: list[str]) -> None:
        logf("syncing %d discovered test IDs", len(discovered_ids))

        # First pass only decides whether there is anything to do.
        if self._plan(discovered_ids, announce=True)[2:] == ([], []):
            return

        # Another job (matrix shard, parallel workflow) may have changed the sheet since that
        # read. Re-read right before writing and recompute row indexes and ids to append from
        # the fresh data. Only a few ms of race remain: run sync from a single job.
        result, test_id_idx, rows_to_delete, to_add = self._plan(discovered_ids, announce=False)
        primary = result.primary
        svc: Any = result.service

        if rows_to_delete:
            requests = [
                {
                    "deleteDimension": {
                        "range": {
                            "sheetId": primary.sheet_id,
                            "dimension": "ROWS",
                            "startIndex": row_idx,
                            "endIndex": row_idx + 1,
                        }
                    }
                }
                for row_idx in sorted(rows_to_delete, reverse=True)  # avoid index shifting
            ]
            svc.spreadsheets().batchUpdate(
                spreadsheetId=self._config.spreadsheet_id,
                body={"requests": requests},
            ).execute()
            logf("deleted %d rows from spreadsheet", len(rows_to_delete))

        # Append new rows.
        if to_add:
            header_len = len(primary.header)
            values: list[list[Any]] = []
            for id_ in to_add:
                row: list[Any] = [""] * header_len
                row[test_id_idx] = id_
                values.append(row)
            svc.spreadsheets().values().append(
                spreadsheetId=self._config.spreadsheet_id,
                range=primary.sheet_name,
                valueInputOption="RAW",
                body={"values": values},
            ).execute()
            logf("appended %d new test IDs to spreadsheet", len(to_add))

    def _plan(
        self, discovered_ids: list[str], *, announce: bool
    ) -> tuple[Any, int, list[int], list[str]]:
        """Read the sheet; return (fetch result, testId column, rows to delete, ids to append)."""
        result = self._client.fetch_all()
        primary = result.primary

        test_id_idx = _index_of(primary.header, self._config.test_id_column)
        if test_id_idx < 0:
            raise ValueError(
                f"column {self._config.test_id_column!r} not found in sheet {primary.sheet_name!r}"
            )

        discovered_set = {normalize_test_id(id_) for id_ in discovered_ids}

        # Determine which file paths are "owned" by this sync.
        owned_files: set[str] = set()
        owned_bases: set[str] = set()
        for id_ in discovered_ids:
            nid = normalize_test_id(id_)
            sep = nid.find(" > ")
            if sep >= 0:
                file = nid[:sep]
                owned_files.add(file)
                base_sep = file.rfind("/")
                owned_bases.add(file[base_sep + 1 :] if base_sep >= 0 else file)

        # result.entries includes the reference sheets: an id listed there is not appended.
        existing_map = {
            normalize_test_id(e.test_id): e.test_id for e in [*primary.entries, *result.entries]
        }

        rows_to_delete = _stale_rows(primary.entries, owned_files, owned_bases, discovered_set)

        allow_deletes = os.environ.get("SKIPPER_SYNC_ALLOW_DELETE", "false").lower() == "true"
        if rows_to_delete and not allow_deletes:
            if announce:
                warn(
                    f"{len(rows_to_delete)} orphaned row(s) found but not deleted. "
                    "Set SKIPPER_SYNC_ALLOW_DELETE=true to prune them."
                )
            rows_to_delete = []

        to_add = [id_ for id_ in discovered_ids if normalize_test_id(id_) not in existing_map]
        return result, test_id_idx, rows_to_delete, to_add


def _stale_rows(
    entries: list[TestEntry],
    owned_files: set[str],
    owned_bases: set[str],
    discovered_set: set[str],
) -> list[int]:
    """Sheet row indices (0-based; row 0 is the header) to delete.

    Uses each entry's real row index, since blank rows are skipped on fetch.
    """
    rows: list[int] = []
    for entry in entries:
        nid = normalize_test_id(entry.test_id)
        sep = nid.find(" > ")
        if sep < 0:
            # Malformed row — clean it up unconditionally.
            rows.append(entry.row)
            continue
        file = nid[:sep]
        owned = file in owned_files
        if not owned and "/" not in file:
            owned = file in owned_bases
        if owned and nid not in discovered_set:
            rows.append(entry.row)
    return rows
