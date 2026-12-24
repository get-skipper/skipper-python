from __future__ import annotations

from typing import Any

import httplib2
import pytest
from googleapiclient.errors import HttpError
from skipper_core import retry


def _error(status: int, **headers: str) -> HttpError:
    return HttpError(httplib2.Response({"status": status, **headers}), b"{}")


class _Request:
    def __init__(self, *errors: HttpError) -> None:
        self.errors = list(errors)
        self.calls = 0

    def execute(self) -> Any:
        self.calls += 1
        if self.errors:
            raise self.errors.pop(0)
        return "ok"


@pytest.fixture
def delays(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    slept: list[float] = []
    monkeypatch.setattr(retry.time, "sleep", slept.append)
    return slept


def test_retry_delay() -> None:
    assert retry.retry_delay(0, "2") == 2
    assert retry.retry_delay(0, "3600") == 60
    assert 2 <= retry.retry_delay(2, "soon") < 4


def test_429_twice_then_success(delays: list[float]) -> None:
    quota = _error(429, **{"retry-after": "3"})
    request = _Request(quota, quota)
    assert retry.execute_read(request) == "ok"
    assert request.calls == 3
    assert delays == [3.0, 3.0]


def test_gives_up_after_four_attempts(delays: list[float]) -> None:
    request = _Request(*[_error(503)] * 5)
    with pytest.raises(HttpError):
        retry.execute_read(request)
    assert request.calls == 4
    assert len(delays) == 3


def test_403_is_not_retried(delays: list[float]) -> None:
    request = _Request(_error(403))
    with pytest.raises(HttpError):
        retry.execute_read(request)
    assert request.calls == 1
    assert delays == []
