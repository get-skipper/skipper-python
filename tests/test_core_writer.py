from skipper_core import client
from skipper_core.writer import _stale_rows


def test_stale_rows_uses_real_row_index_with_blank_rows() -> None:
    # Sheet: 0 header, 1 "a.py > keep", 2 blank (skipped on fetch), 3 "a.py > gone".
    entries = [
        client.TestEntry(test_id="a.py > keep", disabled_until=None, row=1),
        client.TestEntry(test_id="a.py > gone", disabled_until=None, row=3),
    ]
    assert _stale_rows(entries, {"a.py"}, {"a.py"}, {"a.py > keep"}) == [3]


def _result(rows: list[list[str]], entries: list[client.TestEntry]) -> client.FetchAllResult:
    from unittest.mock import MagicMock

    primary = client.SheetFetchResult(sheet_name="S", sheet_id=7, header=rows[0], entries=entries)
    return client.FetchAllResult(primary=primary, entries=entries, service=MagicMock())


def _writer(results: list[client.FetchAllResult]):  # type: ignore[no-untyped-def]
    from unittest.mock import MagicMock

    from skipper_core import SkipperConfig
    from skipper_core.credentials import FileCredentials
    from skipper_core.writer import SheetsWriter

    w = SheetsWriter(
        SkipperConfig(spreadsheet_id="id", credentials=FileCredentials(path="./x.json"))
    )
    w._client = MagicMock()
    w._client.fetch_all.side_effect = results
    return w


def test_sync_skips_append_when_another_job_added_the_id(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    e = client.TestEntry(test_id="a.py > t", disabled_until=None, row=1)
    first = _result([["testId"]], [])
    second = _result([["testId"], ["a.py > t"]], [e])
    w = _writer([first, second])
    w.sync(["a.py > t"])
    assert not second.service.spreadsheets().values().append.called
    assert w._client.fetch_all.call_count == 2


def test_sync_deletes_using_row_index_of_fresh_read(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("SKIPPER_SYNC_ALLOW_DELETE", "true")
    keep = client.TestEntry(test_id="a.py > keep", disabled_until=None, row=1)
    gone_old = client.TestEntry(test_id="a.py > gone", disabled_until=None, row=1)
    gone_new = client.TestEntry(test_id="a.py > gone", disabled_until=None, row=2)
    first = _result([["testId"], ["a.py > gone"]], [gone_old])
    # a row was inserted above "gone" between the two reads
    second = _result([["testId"], ["a.py > keep"], ["a.py > gone"]], [keep, gone_new])
    w = _writer([first, second])
    w.sync(["a.py > keep"])
    body = second.service.spreadsheets().batchUpdate.call_args.kwargs["body"]
    assert body["requests"][0]["deleteDimension"]["range"]["startIndex"] == 2


def test_sync_reads_once_when_up_to_date() -> None:
    e = client.TestEntry(test_id="a.py > t", disabled_until=None, row=1)
    w = _writer([_result([["testId"], ["a.py > t"]], [e])])
    w.sync(["a.py > t"])
    assert w._client.fetch_all.call_count == 1
