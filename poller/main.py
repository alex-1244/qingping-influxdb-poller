import logging

import config
from qingping_client import QingpingClient
from influx_writer import InfluxWriter

logger = logging.getLogger(__name__)


def poll_once(client: QingpingClient, writer: InfluxWriter) -> None:
    """Execute a single poll cycle: fetch device data and write to InfluxDB."""
    logger.info("Starting poll cycle")

    devices = client.get_devices()
    logger.info("API returned %d device(s)", len(devices))

    # Filter out devices with no data
    devices_with_data = [d for d in devices if d.get("data")]
    if not devices_with_data:
        logger.warning("No devices returned data this cycle")
        return

    count = writer.write_readings(devices_with_data)
    logger.info("Poll cycle complete — wrote %d point(s)", count)

    # Log a sample reading for quick verification
    for device in devices_with_data:
        info = device.get("info", {})
        data = device.get("data", {})
        logger.info(
            "  %s (%s): temp=%.1f°C, humidity=%.1f%%, co2=%d ppm",
            info.get("name", "?"),
            info.get("mac", "?"),
            data.get("temperature", {}).get("value", 0),
            data.get("humidity", {}).get("value", 0),
            data.get("co2", {}).get("value", 0),
        )


def create_client() -> QingpingClient:
    return QingpingClient(config.QINGPING_APP_KEY, config.QINGPING_APP_SECRET)


def create_writer() -> InfluxWriter:
    return InfluxWriter(
        config.INFLUXDB_HOST, config.INFLUXDB_PORT, config.INFLUXDB_DATABASE
    )
