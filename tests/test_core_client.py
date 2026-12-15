"""Tests for skipper_core.SheetsClient date parsing and merge logic."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from skipper_core.client import (
    SheetsClient,
    TestEntry,
    _merge_entries,
    _more_restrictive,
    _parse_date,
)


class TestParseDate:
    def test_parses_iso_date_returns_midnight_next_day_utc(self) -> None:
        dt = _parse_date("2026-06-01")
        assert dt is not None
        # Disabled through end of June 1 UTC → re-enables 2026-06-02T00:00:00Z
        assert dt.year == 2026
        assert dt.month == 6
        assert dt.day == 2
        assert dt.hour == 0
        assert dt.minute == 0
        assert dt.second == 0
        assert dt.tzinfo == timezone.utc

    def test_returns_none_for_empty(self) -> None:
        assert _parse_date("") is None
        assert _parse_date("   ") is None

    def test_raises_for_non_padded_date(self) -> None:
        with pytest.raises(ValueError, match="YYYY-MM-DD"):
            _parse_date("2026-4-1", row_num=3)

    def test_raises_includes_row_number(self) -> None:
        with pytest.raises(ValueError, match="row 5"):
            _parse_date("01/06/2026", row_num=5)

    def test_raises_for_datetime_string(self) -> None:
        with pytest.raises(ValueError, match="YYYY-MM-DD"):
            _parse_date("2026-06-01T12:00:00Z")

    def test_raises_for_invalid_format(self) -> None:
        with pytest.raises(ValueError, match="YYYY-MM-DD"):
            _parse_date("not-a-date")


class TestMoreRestrictive:
    def test_none_candidate_is_not_more_restrictive(self) -> None:
        current = datetime(2030, 1, 1, tzinfo=timezone.utc)
        assert _more_restrictive(None, current) is False

    def test_none_current_makes_candidate_more_restrictive(self) -> None:
        candidate = datetime(2030, 1, 1, tzinfo=timezone.utc)
        assert _more_restrictive(candidate, None) is True

    def test_later_candidate_is_more_restrictive(self) -> None:
        candidate = datetime(2030, 6, 1, tzinfo=timezone.utc)
        current = datetime(2030, 1, 1, tzinfo=timezone.utc)
        assert _more_restrictive(candidate, current) is True

    def test_earlier_candidate_is_not_more_restrictive(self) -> None:
        candidate = datetime(2030, 1, 1, tzinfo=timezone.utc)
        current = datetime(2030, 6, 1, tzinfo=timezone.utc)
        assert _more_restrictive(candidate, current) is False


class TestMergeEntries:
    def test_new_entries_are_appended(self) -> None:
        incoming = [TestEntry(test_id="tests/a.py > test_x", disabled_until=None)]
        result = _merge_entries([], incoming)
        assert len(result) == 1
        assert result[0].test_id == "tests/a.py > test_x"

    def test_duplicate_keeps_most_restrictive_date(self) -> None:
        later = datetime(2030, 6, 1, tzinfo=timezone.utc)
        earlier = datetime(2030, 1, 1, tzinfo=timezone.utc)
        existing = [TestEntry(test_id="tests/a.py > test_x", disabled_until=earlier)]
        incoming = [TestEntry(test_id="tests/a.py > test_x", disabled_until=later)]
        result = _merge_entries(existing, incoming)
        assert len(result) == 1
        assert result[0].disabled_until == later

    def test_case_insensitive_deduplication(self) -> None:
        later = datetime(2030, 6, 1, tzinfo=timezone.utc)
        existing = [TestEntry(test_id="tests/a.py > Test_X", disabled_until=None)]
        incoming = [TestEntry(test_id="tests/a.py > test_x", disabled_until=later)]
        result = _merge_entries(existing, incoming)
        assert len(result) == 1
        assert result[0].disabled_until == later

    def test_non_overlapping_entries_preserved(self) -> None:
        existing = [TestEntry(test_id="tests/a.py > test_a", disabled_until=None)]
        incoming = [TestEntry(test_id="tests/b.py > test_b", disabled_until=None)]
        result = _merge_entries(existing, incoming)
        assert len(result) == 2


class TestFetchSheetMalformedDate:
    def test_bad_row_is_kept_enabled_with_warning_and_valid_rows_apply(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from unittest.mock import MagicMock

        from skipper_core import SkipperConfig
        from skipper_core.client import SheetsClient
        from skipper_core.credentials import FileCredentials

        alerts: list[str] = []
        monkeypatch.setattr("skipper_core.client.alert", alerts.append)
        svc = MagicMock()
        svc.spreadsheets().values().get().execute.return_value = {
            "values": [
                ["testId", "disabledUntil"],
                ["a.py > bad", "not-a-date"],
                ["a.py > good", "2999-01-01"],
            ]
        }
        config = SkipperConfig(
            spreadsheet_id="id", credentials=FileCredentials(path="./service-account.json")
        )
        res = SheetsClient(config)._fetch_sheet(svc, "Sheet1", {"sheets": []})
        by_id = {e.test_id: e.disabled_until for e in res.entries}
        assert by_id["a.py > bad"] is None
        assert by_id["a.py > good"] is not None
        assert len(alerts) == 1
        assert "row 2" in alerts[0] and "Sheet1" in alerts[0] and "YYYY-MM-DD" in alerts[0]


class TestScope:
    def test_readonly_scope_unless_sync(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("SKIPPER_MODE", raising=False)
        assert SheetsClient(None).scope.endswith("/spreadsheets.readonly")  # type: ignore[arg-type]
        monkeypatch.setenv("SKIPPER_MODE", "sync")
        assert SheetsClient(None).scope.endswith("/spreadsheets")  # type: ignore[arg-type]

    def test_explicit_writable_overrides_mode(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("SKIPPER_MODE", raising=False)
        assert SheetsClient(None, writable=True).scope.endswith("/spreadsheets")  # type: ignore[arg-type]


class TestAccessToken:
    def test_token_replaces_service_account_key(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("SKIPPER_ACCESS_TOKEN", "tok")
        client = SheetsClient(None)  # type: ignore[arg-type]  # config is never touched
        assert client._credentials().token == "tok"
