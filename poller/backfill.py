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
        try:
            seed = writer.earliest_timestamp(mac)
        except Exception:
            logger.error(
                "%s (%s): failed to query earliest point from InfluxDB", name, mac
            )
            raise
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
                # Assign `devices` only after seeding succeeds, so a failure
                # here retries the whole initialization next cycle.
                found = _load_devices(client)
                logger.info("Backfilling %d device(s)", len(found))
                cursors = _seed_cursors(found, writer, chunk_seconds)
                devices = found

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
        for _ in range(max(1, config.BACKFILL_INTERVAL_SECONDS)):
            if _shutdown:
                break
            time.sleep(1)

    logger.info("Backfill worker shut down cleanly")


if __name__ == "__main__":
    run()
