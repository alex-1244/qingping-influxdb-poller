# Historical Backfill Worker Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A separate container that walks backward in time from the earliest stored reading, backfilling historical Qingping data into InfluxDB until it hits the beginning of the device's recorded data.

**Architecture:** Pure cursor state machine (`backfill_cursor.py`, unit-tested) + I/O orchestration loop (`backfill.py`) reusing the existing `QingpingClient` and `InfluxWriter`. Ships in the existing poller image with a `command` override in compose; deployed by rebuilding the image and updating the `qingping` Portainer stack.

**Tech Stack:** Python 3.11, influxdb 5.x client, pytest (dev-only), Docker buildx, Portainer API.

**Spec:** `docs/superpowers/specs/2026-06-03-backfill-worker-design.md`

**Conventions:** Run tests from the `poller/` directory: `python -m pytest tests -v`. All timestamps are epoch **seconds** (matches `get_device_history` and `write_points(time_precision="s")`).

---

### Task 1: BackfillCursor state machine (TDD)

**Files:**
- Create: `poller/backfill_cursor.py`
- Create: `poller/tests/__init__.py` (empty)
- Create: `poller/requirements-dev.txt`
- Test: `poller/tests/test_backfill_cursor.py`

- [ ] **Step 1: Create dev requirements and install pytest**

`poller/requirements-dev.txt`:

```
pytest==8.*
```

Run: `pip install -r poller/requirements-dev.txt`

- [ ] **Step 2: Write the failing tests**

Create empty `poller/tests/__init__.py`, then `poller/tests/test_backfill_cursor.py`:

```python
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
```

- [ ] **Step 3: Run tests to verify they fail**

Run (from `poller/`): `python -m pytest tests -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'backfill_cursor'`

- [ ] **Step 4: Write the implementation**

`poller/backfill_cursor.py`:

```python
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
```

- [ ] **Step 5: Run tests to verify they pass**

Run (from `poller/`): `python -m pytest tests -v`
Expected: 7 passed

- [ ] **Step 6: Commit**

```bash
git add poller/backfill_cursor.py poller/tests/__init__.py poller/tests/test_backfill_cursor.py poller/requirements-dev.txt
git commit -m "Add BackfillCursor state machine with tests"
```

---

### Task 2: InfluxWriter — real device name + earliest_timestamp

**Files:**
- Modify: `poller/influx_writer.py:84-124` (write_history signature) and add `earliest_timestamp`

- [ ] **Step 1: Change `write_history` to take the device name**

In `poller/influx_writer.py`, change the method signature and the tag line:

```python
    def write_history(self, mac: str, device_name: str, readings: list[dict]) -> int:
        """Write historical readings (from get_device_history) to InfluxDB.

        Returns the number of points written.
        """
```

and inside the point dict, replace

```python
                    "tags": {"device_mac": mac, "device_name": "backfill"},
```

with

```python
                    "tags": {"device_mac": mac, "device_name": device_name},
```

(No callers exist yet — `write_history` is dead code until Task 3 — so no call sites to update.)

- [ ] **Step 2: Add `earliest_timestamp` method**

Append to the `InfluxWriter` class in `poller/influx_writer.py`:

```python
    def earliest_timestamp(self, mac: str) -> int | None:
        """Epoch seconds of the oldest air_quality point for a device, or None."""
        result = self._client.query(
            "SELECT * FROM air_quality WHERE device_mac = $mac "
            "ORDER BY time ASC LIMIT 1",
            bind_params={"mac": mac},
            epoch="s",
        )
        points = list(result.get_points())
        return points[0]["time"] if points else None
```

- [ ] **Step 3: Sanity-check the module compiles**

Run (from `poller/`): `python -c "import ast; ast.parse(open('influx_writer.py').read())"`
Expected: no output, exit 0

- [ ] **Step 4: Commit**

```bash
git add poller/influx_writer.py
git commit -m "write_history: tag real device name; add earliest_timestamp query"
```

---

### Task 3: Config vars + backfill worker entrypoint

**Files:**
- Modify: `poller/config.py` (append three vars)
- Create: `poller/backfill.py`

- [ ] **Step 1: Add backfill config vars**

Append to `poller/config.py` after the existing optional vars:

```python
BACKFILL_CHUNK_DAYS: int = int(os.environ.get("BACKFILL_CHUNK_DAYS", "7"))
BACKFILL_INTERVAL_SECONDS: int = int(os.environ.get("BACKFILL_INTERVAL_SECONDS", "600"))
BACKFILL_EMPTY_LIMIT: int = int(os.environ.get("BACKFILL_EMPTY_LIMIT", "4"))
```

- [ ] **Step 2: Write `poller/backfill.py`**

```python
import logging
import signal
import sys
import time

import config
from backfill_cursor import BackfillCursor
from main import create_client, create_writer
from qingping_client import QingpingAPIError, QingpingAuthError

# ---------------------------------------------------------------------------
# Logging setup
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=getattr(logging, config.LOG_LEVEL, logging.INFO),
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    stream=sys.stdout,
)
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Graceful shutdown
# ---------------------------------------------------------------------------
_shutdown = False


def _handle_signal(signum, _frame):
    global _shutdown
    logger.info("Received signal %s — shutting down gracefully", signum)
    _shutdown = True


signal.signal(signal.SIGTERM, _handle_signal)
signal.signal(signal.SIGINT, _handle_signal)

# ---------------------------------------------------------------------------
# Worker
# ---------------------------------------------------------------------------


def _load_devices(client) -> list[tuple[str, str]]:
    """Return [(mac, name)] for all devices visible to the API key."""
    devices = []
    for device in client.get_devices():
        info = device.get("info", {})
        mac = info.get("mac")
        if mac:
            devices.append((mac, info.get("name", "unknown")))
    return devices


def _seed_cursors(devices, writer, chunk_seconds) -> dict[str, BackfillCursor]:
    cursors = {}
    for mac, name in devices:
        seed = writer.earliest_timestamp(mac)
        if seed is None:
            seed = int(time.time())
            logger.info("%s (%s): no data in InfluxDB, starting from now", name, mac)
        else:
            logger.info("%s (%s): earliest stored point is %d", name, mac, seed)
        cursors[mac] = BackfillCursor(
            start_ts=seed,
            chunk_seconds=chunk_seconds,
            empty_limit=config.BACKFILL_EMPTY_LIMIT,
        )
    return cursors


def _backfill_device(mac, name, cursor, client, writer) -> None:
    start_time, end_time = cursor.window()
    logger.info("%s (%s): fetching window %d..%d", name, mac, start_time, end_time)

    readings = client.get_device_history(mac, start_time, end_time)
    written = writer.write_history(mac, name, readings)

    if readings and written == 0:
        # InfluxDB write failed (write_history logged it) — retry this window
        logger.warning("%s (%s): write failed, window will be retried", name, mac)
        return

    cursor.record_result(len(readings))
    if cursor.done:
        logger.info("%s (%s): backfill complete (empty-window limit reached)", name, mac)


def run() -> None:
    logger.info("Qingping backfill worker starting")
    logger.info(
        "Config: chunk=%dd, interval=%ds, empty_limit=%d, influx=%s:%d/%s",
        config.BACKFILL_CHUNK_DAYS,
        config.BACKFILL_INTERVAL_SECONDS,
        config.BACKFILL_EMPTY_LIMIT,
        config.INFLUXDB_HOST,
        config.INFLUXDB_PORT,
        config.INFLUXDB_DATABASE,
    )

    client = create_client()
    writer = create_writer()
    chunk_seconds = config.BACKFILL_CHUNK_DAYS * 86400

    devices: list[tuple[str, str]] | None = None
    cursors: dict[str, BackfillCursor] = {}

    while not _shutdown:
        try:
            if devices is None:
                devices = _load_devices(client)
                logger.info("Backfilling %d device(s)", len(devices))
                cursors = _seed_cursors(devices, writer, chunk_seconds)

            active = [(m, n) for m, n in devices if not cursors[m].done]
            if not active:
                logger.info("Backfill complete for all devices — idling")
                while not _shutdown:
                    time.sleep(1)
                break

            for mac, name in active:
                if _shutdown:
                    break
                try:
                    _backfill_device(mac, name, cursors[mac], client, writer)
                except (QingpingAuthError, QingpingAPIError):
                    logger.exception(
                        "%s: API error — window will be retried next cycle", mac
                    )
        except Exception:
            logger.exception("Unexpected error — retrying next cycle")

        # Sleep in small increments so we respond to shutdown signals promptly
        for _ in range(config.BACKFILL_INTERVAL_SECONDS):
            if _shutdown:
                break
            time.sleep(1)

    logger.info("Backfill worker shut down cleanly")


if __name__ == "__main__":
    run()
```

- [ ] **Step 3: Verify everything still passes and modules parse**

Run (from `poller/`):

```
python -m pytest tests -v
python -c "import ast; ast.parse(open('backfill.py').read()); ast.parse(open('config.py').read())"
```

Expected: 7 passed; no parse errors. (Full import of `backfill.py` requires env vars, so we only parse-check.)

- [ ] **Step 4: Commit**

```bash
git add poller/config.py poller/backfill.py
git commit -m "Add backfill worker entrypoint and config vars"
```

---

### Task 4: Compose services

**Files:**
- Modify: `docker-compose.yml` (after the `poller` service)
- Modify: `docker-compose.portainer.yml` (after the `poller` service)
- Modify: `.env.example` (document new vars)

- [ ] **Step 1: Add `backfill` service to `docker-compose.yml`**

Insert after the `poller` service block (before `volumes:`):

```yaml
  backfill:
    build: ./poller
    command: ["python", "-u", "backfill.py"]
    env_file:
      - .env
    depends_on:
      - influxdb
    restart: unless-stopped
```

- [ ] **Step 2: Add `backfill` service to `docker-compose.portainer.yml`**

Insert after the `poller` service block (before `volumes:`):

```yaml
  backfill:
    image: localhost:5000/qingping-poller:latest
    command: ["python", "-u", "backfill.py"]
    environment:
      - QINGPING_APP_KEY=${QINGPING_APP_KEY}
      - QINGPING_APP_SECRET=${QINGPING_APP_SECRET}
      - INFLUXDB_HOST=${INFLUXDB_HOST:-influxdb}
      - INFLUXDB_PORT=${INFLUXDB_PORT:-8086}
      - INFLUXDB_DATABASE=${INFLUXDB_DATABASE:-airquality}
      - BACKFILL_CHUNK_DAYS=${BACKFILL_CHUNK_DAYS:-7}
      - BACKFILL_INTERVAL_SECONDS=${BACKFILL_INTERVAL_SECONDS:-600}
      - BACKFILL_EMPTY_LIMIT=${BACKFILL_EMPTY_LIMIT:-4}
      - LOG_LEVEL=${LOG_LEVEL:-INFO}
    depends_on:
      - influxdb
    restart: unless-stopped
```

- [ ] **Step 3: Document the new vars in `.env.example`**

Append (preserving the file's existing format — check it first since it has uncommitted local changes; only append, don't rewrite):

```
# Backfill worker (optional)
BACKFILL_CHUNK_DAYS=7
BACKFILL_INTERVAL_SECONDS=600
BACKFILL_EMPTY_LIMIT=4
```

- [ ] **Step 4: Validate compose files**

```
docker compose -f docker-compose.yml config --quiet
docker compose -f docker-compose.portainer.yml config --quiet
```

Expected: exit 0 for both (warnings about unset QINGPING vars are fine for the portainer file).

- [ ] **Step 5: Commit (compose files only — leave the user's other `.env.example` edits unstaged if unrelated)**

```bash
git add docker-compose.yml docker-compose.portainer.yml .env.example
git commit -m "Add backfill service to compose stacks"
```

Note: `.env.example` has a pre-existing uncommitted modification. Show the user the full diff of `.env.example` before staging; if the pre-existing change is unrelated to backfill, ask whether to include it.

---

### Task 5: Build, push, and redeploy to the Pi

**Files:** none modified

- [ ] **Step 1: Rebuild and push the arm64 image**

```powershell
docker buildx build --platform linux/arm64 -t 192.168.0.104:5000/qingping-poller:latest --push ./poller
```

Expected: `pushing manifest ... done`

- [ ] **Step 2: Update the `qingping` stack via Portainer API (stack Id=2, endpoint 3)**

Secrets: read `QINGPING_APP_KEY` / `QINGPING_APP_SECRET` from local `.env`; `$token` is the session-provided Portainer API token. Never print either.

```powershell
$envVars = @{}; Get-Content .env | Where-Object { $_ -match '^\s*([^#][^=]*)=(.*)$' } | ForEach-Object { $envVars[$Matches[1].Trim()] = $Matches[2].Trim() }
$headers = @{ 'X-API-Key' = $token }
$body = @{
  stackFileContent = (Get-Content docker-compose.portainer.yml -Raw)
  env              = @(
    @{ name = 'QINGPING_APP_KEY';    value = $envVars['QINGPING_APP_KEY'] },
    @{ name = 'QINGPING_APP_SECRET'; value = $envVars['QINGPING_APP_SECRET'] }
  )
  prune            = $false
  pullImage        = $true
} | ConvertTo-Json -Depth 5
Invoke-RestMethod -Method Put -Uri 'https://192.168.0.104:9443/api/stacks/2?endpointId=3' `
  -Headers $headers -ContentType 'application/json' -Body $body -SkipCertificateCheck
```

Expected: JSON response for stack `qingping`; a new `qingping-backfill-1` container appears.

- [ ] **Step 3: Verify containers**

```powershell
$headers = @{ 'X-API-Key' = $token }
(Invoke-RestMethod -Uri 'https://192.168.0.104:9443/api/endpoints/3/docker/containers/json' -Headers $headers -SkipCertificateCheck) |
  ForEach-Object { "$($_.Names -join ',') | $($_.State) | $($_.Status)" }
```

Expected: `qingping-backfill-1` running alongside poller/influxdb/grafana/registry.

- [ ] **Step 4: Verify backfill logs**

Fetch logs for the backfill container (same pattern as the poller — note Docker's multiplexed log stream needs byte-decoding):

```powershell
$headers = @{ 'X-API-Key' = $token }
$bf = (Invoke-RestMethod -Uri 'https://192.168.0.104:9443/api/endpoints/3/docker/containers/json' -Headers $headers -SkipCertificateCheck) |
  Where-Object { ($_.Names -join ',') -match 'backfill' }
Invoke-WebRequest -Uri "https://192.168.0.104:9443/api/endpoints/3/docker/containers/$($bf.Id)/logs?stdout=true&stderr=true&tail=60" `
  -Headers $headers -SkipCertificateCheck
```

Expected log content: "Qingping backfill worker starting", a per-device "earliest stored point" line, "fetching window", and "Wrote N historical point(s) to InfluxDB".

- [ ] **Step 5: Verify history landed in InfluxDB**

```powershell
Invoke-RestMethod -Uri 'http://192.168.0.104:8086/query?db=airquality&q=SELECT%20*%20FROM%20air_quality%20ORDER%20BY%20time%20ASC%20LIMIT%203'
```

Expected: oldest rows now predate the deployment time (history from before today appears). Re-run after 10+ minutes to see the boundary move further back.

---

## Self-review notes

- Spec coverage: cursor machine + tests (Task 1), writer changes (Task 2), config + worker loop incl. idle-when-done, retry-window-on-error, device-list-retry (Task 3), both compose files (Task 4), deploy + verification (Task 5). Spec's error-handling table maps to `_backfill_device` (write failure → no advance) and the `except` blocks in `run()`.
- Signatures consistent: `BackfillCursor(start_ts, chunk_seconds, empty_limit)` / `.window()` / `.record_result(n)` / `.done` used identically in tests (Task 1) and `backfill.py` (Task 3); `write_history(mac, device_name, readings)` defined in Task 2, called as `write_history(mac, name, readings)` in Task 3.
- No placeholders; all code complete.
- `.env.example` pre-existing local modification: explicitly flagged in Task 4 Step 5.
