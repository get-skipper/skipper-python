from __future__ import annotations

import random
import time
from typing import Any

from googleapiclient.errors import HttpError  # type: ignore[import-untyped,unused-ignore]

from .logger import logf

_ATTEMPTS = 4
_RETRY_STATUSES = {429, 500, 502, 503, 504}


def retry_delay(retry: int, retry_after: str | None) -> float:
    """Seconds before retry number ``retry`` (from 0): Retry-After, else 0.5, 1, 2 plus jitter."""
    # shortcut: only the delta-seconds form of Retry-After; the date form falls back to backoff.
    if retry_after and retry_after.isdigit() and int(retry_after) > 0:
        return float(min(int(retry_after), 60))
    return float(0.5 * 2**retry * (1 + random.random()))


def execute_read(request: Any) -> Any:
    """``request.execute()`` retried on quota and transient server errors.

    Only for reads: repeating an append or a row deletion could corrupt the sheet.
    """
    for retry in range(_ATTEMPTS - 1):
        try:
            return request.execute()
        except HttpError as exc:
            status = exc.resp.status
            if status not in _RETRY_STATUSES:
                raise
            delay = retry_delay(retry, exc.resp.get("retry-after"))
            logf(
                "Sheets API returned %s; retry %d/%d in %.1fs",
                status,
                retry + 1,
                _ATTEMPTS - 1,
                delay,
            )
            time.sleep(delay)
    return request.execute()
