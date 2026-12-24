"""Runs conformance/cases.json, shared by every Skipper port (master copy: get-skipper/skipper)."""

from __future__ import annotations

import base64
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
import skipper_core.client as client_module
from skipper_core.client import SheetsClient
from skipper_core.config import SkipperConfig
from skipper_core.credentials import Base64Credentials
from skipper_core.policy import get_load_info
from skipper_core.resolver import SkipperResolver
from skipper_core.testid import normalize_test_id
from skipper_core.writer import SheetsWriter

CASES: dict[str, list[dict[str, Any]]] = json.loads(
    (Path(__file__).parent.parent / "conformance" / "cases.json").read_text(encoding="utf-8")
)


class FakeSheets:
    """Stands in for the Google client: tab name -> rows, header included."""

    def __init__(self) -> None:
        self.tabs: dict[str, list[list[str]]] = {}
        self.down = False
        self.service = MagicMock()
        api = self.service.spreadsheets.return_value
        api.get.return_value.execute.side_effect = self._metadata
        api.values.return_value.get.side_effect = self._values

    def _metadata(self) -> dict[str, Any]:
        if self.down:
            raise OSError("API down")
        return {
            "sheets": [
                {"properties": {"title": title, "sheetId": i}} for i, title in enumerate(self.tabs)
            ]
        }

    def _values(self, **kwargs: Any) -> MagicMock:
        request = MagicMock()
        request.execute.return_value = {"values": self.tabs[kwargs["range"]]}
        return request


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> FakeSheets:
    sheets = FakeSheets()
    monkeypatch.setattr(client_module, "build", lambda *args, **kwargs: sheets.service)
    monkeypatch.setenv("SKIPPER_ACCESS_TOKEN", "token")
    monkeypatch.setenv("SKIPPER_CACHE_FILE", str(tmp_path / "cache.json"))
    monkeypatch.setenv("SKIPPER_CACHE_TTL", "300")
    return sheets


def _config(**kwargs: Any) -> SkipperConfig:
    credentials = Base64Credentials(base64.b64encode(b"{}").decode())
    kwargs.setdefault("sheet_name", "primary")
    return SkipperConfig(spreadsheet_id="sheet-id", credentials=credentials, **kwargs)


def _rows(data: list[list[str]]) -> list[list[str]]:
    return [["testId", "disabledUntil"], *data]


def _iso(value: datetime | None) -> str | None:
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if value else None


def _name(case: dict[str, Any]) -> str:
    return str(case.get("name", case.get("cell", case.get("input"))))


@pytest.mark.parametrize("case", CASES["normalize"], ids=_name)
def test_normalize(case: dict[str, Any]) -> None:
    assert normalize_test_id(case["input"]) == case["expected"]


@pytest.mark.parametrize("case", CASES["dates"], ids=_name)
def test_dates(fake: FakeSheets, case: dict[str, Any]) -> None:
    fake.tabs = {"primary": _rows([["a > t", case["cell"]]])}
    entry = SheetsClient(_config()).fetch_all().entries[0]
    assert _iso(entry.disabled_until) == case["expected"]


@pytest.mark.parametrize("case", CASES["merge"], ids=_name)
def test_merge(fake: FakeSheets, case: dict[str, Any]) -> None:
    fake.tabs = {"primary": _rows(case["primary"])}
    references = [f"ref{i}" for i in range(len(case["references"]))]
    for name, rows in zip(references, case["references"], strict=True):
        fake.tabs[name] = _rows(rows)
    entries = SheetsClient(_config(reference_sheets=references)).fetch_all().entries
    got = {normalize_test_id(e.test_id): _iso(e.disabled_until) for e in entries}
    assert got == case["expected"]


@pytest.mark.parametrize("case", CASES["fallback"], ids=_name)
def test_fallback(
    fake: FakeSheets, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, case: dict[str, Any]
) -> None:
    fake.tabs = {"primary": _rows([["a > t", "2999-01-01"]])}
    fake.tabs["other"] = fake.tabs["primary"]
    monkeypatch.setenv("SKIPPER_FAIL_OPEN", str(case["failOpen"]).lower())
    if case["cache"] != "none":
        sheet = "other" if case["cache"] == "other-config" else "primary"
        SkipperResolver(_config(sheet_name=sheet)).initialize()
        if case["cache"] == "expired":
            cache = tmp_path / "cache.json"
            cache.write_text(json.dumps({**json.loads(cache.read_text()), "ts": 0}))

    fake.down = case["fetch"] == "error"
    resolver = SkipperResolver(_config())
    if case["source"] == "error":
        with pytest.raises(OSError, match="API down"):
            resolver.initialize()
        return
    resolver.initialize()
    info = get_load_info()
    assert info is not None and info.source == case["source"]
    assert resolver.is_test_enabled("a > t") == case["enabled"]


@pytest.mark.parametrize("case", CASES["sync"], ids=_name)
def test_sync(fake: FakeSheets, monkeypatch: pytest.MonkeyPatch, case: dict[str, Any]) -> None:
    fake.tabs = {
        "primary": _rows([[i, ""] for i in case["primary"]]),
        "reference": _rows([[i, ""] for i in case["reference"]]),
    }
    monkeypatch.setenv("SKIPPER_SYNC_ALLOW_DELETE", str(case["allowDelete"]).lower())
    SheetsWriter(_config(reference_sheets=["reference"])).sync(case["discovered"])

    api = fake.service.spreadsheets.return_value
    deleted = [
        r["deleteDimension"]["range"]["startIndex"]
        for call in api.batchUpdate.call_args_list
        for r in call.kwargs["body"]["requests"]
    ]
    appended = [
        row[0]
        for call in api.values.return_value.append.call_args_list
        for row in call.kwargs["body"]["values"]
    ]
    assert deleted == case["deletedRows"]
    assert appended == case["appended"]
