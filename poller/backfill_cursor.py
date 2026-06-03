class BackfillCursor:
    """Pure state machine for backward-walking backfill of one device.

    Walks a fixed-size window backward in time from ``start_ts``. The cursor
    only advances when a result is recorded, so a failed fetch (no call to
    ``record_result``) retries the same window. The device is ``done`` after
    ``empty_limit`` consecutive empty windows.
    """

    def __init__(self, start_ts: int, chunk_seconds: int, empty_limit: int):
        self._cursor = start_ts
        self._chunk = chunk_seconds
        self._empty_limit = empty_limit
        self._empty_streak = 0
        self.done = False

    def window(self) -> tuple[int, int]:
        """The (start_time, end_time) to fetch next. No side effects."""
        return (self._cursor - self._chunk, self._cursor)

    def record_result(self, point_count: int) -> None:
        """Record the outcome of fetching the current window and step back."""
        if point_count == 0:
            self._empty_streak += 1
            if self._empty_streak >= self._empty_limit:
                self.done = True
        else:
            self._empty_streak = 0
        self._cursor -= self._chunk
