import os
import sys
import logging

logger = logging.getLogger(__name__)

CREDENTIALS_HELP = (
    "Get your credentials at https://developer.qingping.co/personal/permissionApply\n"
    "Then pass them via .env file or environment variables. See README.md for details."
)


def _require_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        print(f"Error: {name} is not set.\n{CREDENTIALS_HELP}", file=sys.stderr)
        sys.exit(1)
    return value


# Required
QINGPING_APP_KEY: str = _require_env("QINGPING_APP_KEY")
QINGPING_APP_SECRET: str = _require_env("QINGPING_APP_SECRET")

# Optional with defaults
INFLUXDB_HOST: str = os.environ.get("INFLUXDB_HOST", "influxdb")
INFLUXDB_PORT: int = int(os.environ.get("INFLUXDB_PORT", "8086"))
INFLUXDB_DATABASE: str = os.environ.get("INFLUXDB_DATABASE", "airquality")
POLL_INTERVAL_SECONDS: int = int(os.environ.get("POLL_INTERVAL_SECONDS", "3600"))
LOG_LEVEL: str = os.environ.get("LOG_LEVEL", "INFO").upper()

BACKFILL_CHUNK_DAYS: int = int(os.environ.get("BACKFILL_CHUNK_DAYS", "7"))
BACKFILL_INTERVAL_SECONDS: int = int(os.environ.get("BACKFILL_INTERVAL_SECONDS", "600"))
BACKFILL_EMPTY_LIMIT: int = int(os.environ.get("BACKFILL_EMPTY_LIMIT", "4"))
