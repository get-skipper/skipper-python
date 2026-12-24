from __future__ import annotations

import dataclasses
import os
from datetime import datetime, timedelta, timezone

from .logger import alert


@dataclasses.dataclass
class LoadInfo:
    source: str  # "api", "cache" or "fail-open"
    # normalized test ID → optional spreadsheet columns (owner, issue, reason)
    details: dict[str, dict[str, str]] = dataclasses.field(default_factory=dict)


# The report is built by the process that loaded the sheet.
_load_info: LoadInfo | None = None


def set_load_info(info: LoadInfo | None) -> None:
    global _load_info
    _load_info = info


def get_load_info() -> LoadInfo | None:
    return _load_info


def days_from_env(name: str) -> int | None:
    """A positive whole number from the environment, or None when unset or invalid."""
    raw = os.environ.get(name, "")
    if not raw:
        return None
    if raw.isdigit() and int(raw) > 0:
        return int(raw)
    alert(f'{name} must be a positive whole number; ignoring "{raw}".')
    return None


def check_max_quarantine(entries: dict[str, datetime | None]) -> None:
    """Apply SKIPPER_MAX_QUARANTINE_DAYS: warn, or raise with SKIPPER_MAX_QUARANTINE_FAIL=true."""
    limit = days_from_env("SKIPPER_MAX_QUARANTINE_DAYS")
    if limit is None:
        return
    today = datetime.now(tz=timezone.utc).date()
    # The stored instant is midnight after the last disabled day.
    too_long = [
        test_id
        for test_id, until in entries.items()
        if until is not None and ((until - timedelta(days=1)).date() - today).days > limit
    ]
    if not too_long:
        return
    message = (
        f"{len(too_long)} test(s) disabled for more than {limit} days "
        f"(SKIPPER_MAX_QUARANTINE_DAYS): {', '.join(too_long)}"
    )
    if os.environ.get("SKIPPER_MAX_QUARANTINE_FAIL") == "true":
        raise ValueError(f"[skipper] {message}")
    alert(message)
