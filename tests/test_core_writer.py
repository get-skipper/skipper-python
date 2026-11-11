from skipper_core import client
from skipper_core.writer import _stale_rows


def test_stale_rows_uses_real_row_index_with_blank_rows() -> None:
    # Sheet: 0 header, 1 "a.py > keep", 2 blank (skipped on fetch), 3 "a.py > gone".
    entries = [
        client.TestEntry(test_id="a.py > keep", disabled_until=None, row=1),
        client.TestEntry(test_id="a.py > gone", disabled_until=None, row=3),
    ]
    assert _stale_rows(entries, {"a.py"}, {"a.py"}, {"a.py > keep"}) == [3]
