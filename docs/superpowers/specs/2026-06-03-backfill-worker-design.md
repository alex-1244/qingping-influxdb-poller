# Design: Historical Backfill Worker

**Date:** 2026-06-03
**Status:** Approved

## Goal

Backfill historical temperature/humidity/CO2/battery readings from the Qingping Cloud API into InfluxDB, walking backward in time from the earliest reading already stored until the beginning of the device's recorded data.

## Behavior

An incremental backward-walking worker, running as a **separate container** that shares the poller's image (`localhost:5000/qingping-poller:latest`) with a different command (`python -u backfill.py`).

1. On start: fetch the device list from the Qingping API (MAC + display name per device).
2. Per device, initialize a **cursor** = earliest `air_quality` timestamp in InfluxDB for that `device_mac`. If no data exists for the device, cursor = now.
3. Every `BACKFILL_INTERVAL_SECONDS` (default 600): for each unfinished device, fetch history for the window `[cursor − BACKFILL_CHUNK_DAYS, cursor]`, write the points, then move the cursor back by one chunk — **regardless of whether the window was empty** (this walks past gaps caused by device/Pi downtime).
4. A device is **done** after `BACKFILL_EMPTY_LIMIT` (default 4) **consecutive** empty windows — about a month of silence. A non-empty window resets the counter.
5. When all devices are done: log "backfill complete" and idle indefinitely (stays alive so `restart: unless-stopped` doesn't restart-loop the container).
6. Graceful shutdown on SIGTERM/SIGINT, same pattern as `scheduler.py`.
7. On container restart, cursors are recomputed from InfluxDB (no persisted state). Re-walking a few already-empty windows costs a handful of API calls and then stops again — accepted trade-off for zero state management.

## Components

| Unit | Responsibility |
|---|---|
| `poller/backfill.py` (new) | Worker entrypoint: logging, signals, the every-N-seconds loop; orchestrates client + writer per device |
| `poller/backfill_cursor.py` (new) | `BackfillCursor`: pure cursor-walk state machine (window bounds, step back, empty-streak counting, done flag). No I/O — unit-testable |
| `poller/config.py` (modified) | Add `BACKFILL_CHUNK_DAYS` (7), `BACKFILL_INTERVAL_SECONDS` (600), `BACKFILL_EMPTY_LIMIT` (4) |
| `poller/influx_writer.py` (modified) | `write_history(mac, device_name, readings)` — real device name replaces the hardcoded `"backfill"` tag (prevents split Grafana series). New `earliest_timestamp(mac) -> int \| None` to seed cursors |
| `poller/qingping_client.py` (unchanged) | `get_device_history()` already paginates |
| `docker-compose.yml` + `docker-compose.portainer.yml` (modified) | New `backfill` service: same image as poller, command override, same env + the three new vars |
| `poller/tests/test_backfill_cursor.py` (new) | pytest unit tests for `BackfillCursor` |

## Data flow

```
InfluxDB (earliest point per mac) ──seed──▶ BackfillCursor
Qingping API ──get_device_history(mac, win_start, win_end)──▶ readings
readings ──write_history(mac, real_name, readings)──▶ InfluxDB
empty/non-empty ──▶ cursor.step() ──▶ next window (or done)
```

Idempotency: InfluxDB overwrites points with identical measurement + tags + timestamp, so window overlap with live poller data is harmless. (Note: points previously written with the old `device_name="backfill"` tag would not be overwritten — none exist yet, since `write_history` has never been called in production.)

## Error handling

- Qingping API errors during a window: logged, cursor does **not** advance — the same window retries next cycle (consistent with the scheduler's retry-next-cycle pattern).
- InfluxDB write failure: `write_history` already logs and returns 0; treat as a failed cycle for that device (don't advance cursor, don't count toward empty streak).
- Device list fetch failure on startup: retry next cycle before doing any work.

## Testing

- `BackfillCursor` unit tests (pytest): window bounds, step-back arithmetic, empty-streak reset on data, done after limit, cursor not advancing on error.
- pytest is a dev-only dependency (`poller/requirements-dev.txt`); not installed in the image.
- End-to-end verification happens at deploy: backfill container logs show windows being fetched and points written; Grafana time range extends into the past.

## Deployment

Rebuild + push `192.168.0.104:5000/qingping-poller:latest` (arm64), then update the `qingping` Portainer stack with the new compose content (re-pull image), following the same registry workflow as the initial deployment (see `2026-06-03-pi-registry-deployment-design.md`).

## Out of scope

- Persisting cursor state across restarts
- Backfilling other measurements or devices not visible to the API key
- Rate-limit management beyond the existing retry/backoff in `QingpingClient`
