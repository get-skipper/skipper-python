from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, time, timedelta, timezone

import pytest
from skipper_core import build_report
from skipper_core.policy import LoadInfo, check_max_quarantine, set_load_info


def _enabled_at(days: int) -> datetime:
    """The instant a test disabled through today + days runs again."""
    today = datetime.now(tz=timezone.utc).date()
    return datetime.combine(today + timedelta(days=days + 1), time(), timezone.utc)


def _last_day(days: int) -> str:
    return (_enabled_at(days) - timedelta(days=1)).date().isoformat()


@pytest.fixture(autouse=True)
def _clean(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    for name in ("STALE_DAYS", "MAX_QUARANTINE_DAYS", "MAX_QUARANTINE_FAIL"):
        monkeypatch.delenv(f"SKIPPER_{name}", raising=False)
    set_load_info(None)
    yield
    set_load_info(None)


@pytest.mark.parametrize("source", ["api", "cache", "fail-open"])
def test_reports_the_source(source: str) -> None:
    set_load_info(LoadInfo(source))
    assert build_report({}, [], [])["source"] == source


def test_adds_the_optional_columns() -> None:
    set_load_info(LoadInfo("api", {"a": {"owner": "ann"}}))
    report = build_report({"a": _enabled_at(2)}, [], [])
    assert report["tests"] == [{"test_id": "a", "disabled_until": _last_day(2), "owner": "ann"}]


def test_expired_today_and_stale(monkeypatch: pytest.MonkeyPatch) -> None:
    entries: dict[str, datetime | None] = {
        "today": _enabled_at(-1),
        "recent": _enabled_at(-31),
        "old": _enabled_at(-32),
    }
    assert build_report(entries, [], [])["stale"] == []
    monkeypatch.setenv("SKIPPER_STALE_DAYS", "30")
    report = build_report(entries, [], [])
    assert report["expired_today"] == ["today"]
    assert report["stale"] == ["old"]


def test_max_quarantine(monkeypatch: pytest.MonkeyPatch) -> None:
    entries: dict[str, datetime | None] = {"ok": _enabled_at(10), "long": _enabled_at(11)}
    check_max_quarantine(entries)
    monkeypatch.setenv("SKIPPER_MAX_QUARANTINE_DAYS", "10")
    check_max_quarantine(entries)  # warns only
    monkeypatch.setenv("SKIPPER_MAX_QUARANTINE_FAIL", "true")
    with pytest.raises(ValueError, match="1 test.*: long$"):
        check_max_quarantine(entries)
