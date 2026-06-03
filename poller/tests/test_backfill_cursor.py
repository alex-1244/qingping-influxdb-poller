from backfill_cursor import BackfillCursor

CHUNK = 7 * 86400  # one week in seconds
START = 1_750_000_000


def make_cursor(empty_limit=4):
    return BackfillCursor(start_ts=START, chunk_seconds=CHUNK, empty_limit=empty_limit)


def test_first_window_is_one_chunk_before_start():
    cur = make_cursor()
    assert cur.window() == (START - CHUNK, START)


def test_record_result_steps_window_back_one_chunk():
    cur = make_cursor()
    cur.record_result(42)
    assert cur.window() == (START - 2 * CHUNK, START - CHUNK)


def test_window_unchanged_until_result_recorded():
    cur = make_cursor()
    assert cur.window() == cur.window()  # calling window() has no side effects


def test_not_done_after_fewer_empties_than_limit():
    cur = make_cursor(empty_limit=4)
    for _ in range(3):
        cur.record_result(0)
    assert not cur.done


def test_done_after_limit_consecutive_empties():
    cur = make_cursor(empty_limit=4)
    for _ in range(4):
        cur.record_result(0)
    assert cur.done


def test_data_resets_empty_streak():
    cur = make_cursor(empty_limit=4)
    for _ in range(3):
        cur.record_result(0)
    cur.record_result(5)  # data found — streak resets
    for _ in range(3):
        cur.record_result(0)
    assert not cur.done
    cur.record_result(0)
    assert cur.done


def test_empty_windows_still_advance_cursor():
    cur = make_cursor()
    cur.record_result(0)
    cur.record_result(0)
    assert cur.window() == (START - 3 * CHUNK, START - 2 * CHUNK)
