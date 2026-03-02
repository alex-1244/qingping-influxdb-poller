import logging
import signal
import sys
import time

import config
from main import create_client, create_writer, poll_once
from qingping_client import QingpingAuthError, QingpingAPIError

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
# Main loop
# ---------------------------------------------------------------------------


def run() -> None:
    logger.info("Qingping poller starting")
    logger.info(
        "Config: influx=%s:%d/%s, poll_interval=%ds, log_level=%s",
        config.INFLUXDB_HOST,
        config.INFLUXDB_PORT,
        config.INFLUXDB_DATABASE,
        config.POLL_INTERVAL_SECONDS,
        config.LOG_LEVEL,
    )

    client = create_client()
    writer = create_writer()

    while not _shutdown:
        try:
            poll_once(client, writer)
        except (QingpingAuthError, QingpingAPIError):
            logger.exception("Qingping API error — will retry next cycle")
        except Exception:
            logger.exception("Unexpected error — will retry next cycle")

        # Sleep in small increments so we can respond to shutdown signals promptly
        for _ in range(config.POLL_INTERVAL_SECONDS):
            if _shutdown:
                break
            time.sleep(1)

    logger.info("Poller shut down cleanly")


if __name__ == "__main__":
    run()
