import logging
import time

from influxdb import InfluxDBClient

logger = logging.getLogger(__name__)

MAX_CONNECT_RETRIES = 10
CONNECT_RETRY_INTERVAL = 3  # seconds


class InfluxWriter:
    def __init__(self, host: str, port: int, database: str):
        self._database = database
        self._client = InfluxDBClient(host=host, port=port, database=database)
        self._ensure_database(database, host, port)

    def _ensure_database(self, database: str, host: str, port: int) -> None:
        for attempt in range(1, MAX_CONNECT_RETRIES + 1):
            try:
                self._client.create_database(database)
                logger.info("InfluxDB connected: %s:%d/%s", host, port, database)
                return
            except Exception:
                if attempt == MAX_CONNECT_RETRIES:
                    raise
                logger.warning(
                    "InfluxDB not ready (attempt %d/%d), retrying in %ds...",
                    attempt,
                    MAX_CONNECT_RETRIES,
                    CONNECT_RETRY_INTERVAL,
                )
                time.sleep(CONNECT_RETRY_INTERVAL)

    def write_readings(self, devices: list[dict]) -> int:
        """Extract sensor data from device payloads and write to InfluxDB.

        Returns the number of points written.
        """
        points = []
        for device in devices:
            info = device.get("info", {})
            data = device.get("data", {})

            mac = info.get("mac", "unknown")
            name = info.get("name", "unknown")
            ts = data.get("timestamp", {}).get("value")
            if ts is None:
                logger.warning("Skipping device %s — no timestamp in data", mac)
                continue

            fields: dict[str, float] = {}
            for key in ("temperature", "humidity", "co2", "battery"):
                entry = data.get(key)
                if entry is not None and "value" in entry:
                    fields[key] = float(entry["value"])

            if not fields:
                logger.warning("Skipping device %s — no sensor fields", mac)
                continue

            points.append(
                {
                    "measurement": "air_quality",
                    "tags": {"device_mac": mac, "device_name": name},
                    "time": ts,
                    "fields": fields,
                }
            )

        if not points:
            logger.info("No points to write")
            return 0

        try:
            self._client.write_points(points, time_precision="s")
            logger.info("Wrote %d point(s) to InfluxDB", len(points))
        except Exception:
            logger.exception("Failed to write points to InfluxDB")
            return 0

        return len(points)

    def write_history(self, mac: str, device_name: str, readings: list[dict]) -> int:
        """Write historical readings (from get_device_history) to InfluxDB.

        Returns the number of points written.
        """
        points = []
        for reading in readings:
            ts = reading.get("timestamp", {}).get("value")
            if ts is None:
                continue

            fields: dict[str, float] = {}
            for key in ("temperature", "humidity", "co2", "battery"):
                entry = reading.get(key)
                if entry is not None and "value" in entry:
                    fields[key] = float(entry["value"])

            if not fields:
                continue

            points.append(
                {
                    "measurement": "air_quality",
                    "tags": {"device_mac": mac, "device_name": device_name},
                    "time": ts,
                    "fields": fields,
                }
            )

        if not points:
            logger.info("No historical points to write")
            return 0

        try:
            self._client.write_points(points, time_precision="s")
            logger.info("Wrote %d historical point(s) to InfluxDB", len(points))
        except Exception:
            logger.exception("Failed to write historical points to InfluxDB")
            return 0

        return len(points)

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
