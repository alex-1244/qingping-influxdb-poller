# Qingping Air Quality Monitor → InfluxDB Poller

Polls the Qingping Cloud API on a schedule, fetches CO2, temperature, and humidity readings from your Qingping monitor, and stores them in InfluxDB for visualization in Grafana.

## Features

- Hourly polling of Qingping CO2 & Temp & RH Monitor (CGP22C) via cloud API
- Stores readings in InfluxDB 1.8 (temperature, humidity, CO2, battery)
- Grafana datasource pre-provisioned — ready to build dashboards immediately
- Single `docker compose up` to start the entire stack
- ARM64 compatible (Raspberry Pi 5)
- Automatic OAuth token management with caching and refresh
- Retry with exponential backoff on API failures
- Graceful shutdown on SIGTERM/SIGINT
- Idempotent — re-polling the same data won't create duplicates

## Prerequisites

- **Docker** and **Docker Compose** on your host (Raspberry Pi 5, any Linux, etc.)
- A **Qingping CO2 & Temp & RH Monitor** (or other Qingping Wi-Fi device) set up in the Qingping IoT app
- **API credentials** from the Qingping Developer Platform

## Quick Start

```bash
git clone https://github.com/youruser/qingping-influxdb-poller.git
cd qingping-influxdb-poller
cp .env.example .env
# Edit .env and fill in QINGPING_APP_KEY and QINGPING_APP_SECRET
docker compose up -d
```

## Configuration

All configuration is via environment variables. Set them in your `.env` file or pass them directly.

| Variable | Required | Default | Description |
|---|---|---|---|
| `QINGPING_APP_KEY` | Yes | — | OAuth app key from Qingping Developer Platform |
| `QINGPING_APP_SECRET` | Yes | — | OAuth app secret from Qingping Developer Platform |
| `INFLUXDB_HOST` | No | `influxdb` | InfluxDB hostname (Docker service name) |
| `INFLUXDB_PORT` | No | `8086` | InfluxDB port |
| `INFLUXDB_DATABASE` | No | `airquality` | InfluxDB database name |
| `POLL_INTERVAL_SECONDS` | No | `3600` | Seconds between poll cycles |
| `LOG_LEVEL` | No | `INFO` | Python log level (DEBUG, INFO, WARNING, ERROR) |
| `GF_SECURITY_ADMIN_PASSWORD` | No | `admin` | Grafana admin password |

### Providing Secrets

Three options (choose one):

1. **`.env` file (recommended)**: Copy `.env.example` to `.env`, fill in values. Docker Compose reads it automatically.
2. **Environment variables directly**: `QINGPING_APP_KEY=xxx QINGPING_APP_SECRET=yyy docker compose up -d`
3. **Docker Compose override**: `docker compose run -e QINGPING_APP_KEY=xxx poller`

## Accessing Grafana

Open `http://<your-host-ip>:3000` in a browser.

- Default login: `admin` / `admin` (or whatever you set in `GF_SECURITY_ADMIN_PASSWORD`)
- The **InfluxDB** datasource is already provisioned and set as default
- Create a new dashboard and add panels querying the `air_quality` measurement

### Example Queries

- **CO2**: `SELECT mean("co2") FROM "air_quality" WHERE $timeFilter GROUP BY time($__interval) fill(null)`
- **Temperature**: `SELECT mean("temperature") FROM "air_quality" WHERE $timeFilter GROUP BY time($__interval) fill(null)`
- **Humidity**: `SELECT mean("humidity") FROM "air_quality" WHERE $timeFilter GROUP BY time($__interval) fill(null)`

## Verifying It Works

Check poller logs:

```bash
docker compose logs -f poller
```

Query InfluxDB directly:

```bash
curl 'http://localhost:8086/query?db=airquality&q=SELECT+*+FROM+air_quality+LIMIT+5'
```

## Troubleshooting

| Problem | Solution |
|---|---|
| `QINGPING_APP_KEY is not set` | Make sure your `.env` file exists and contains your credentials |
| `OAuth token request failed` | Verify your app key and secret are correct at the Qingping Developer Platform |
| Poller logs show `401 Unauthorized` | Your credentials may be invalid or expired — regenerate them |
| No data in InfluxDB | Check that your device is online and uploading to the Qingping cloud (verify in the Qingping IoT app) |
| InfluxDB connection refused | Make sure the `influxdb` container is running: `docker compose ps` |
| Grafana shows "No data" | Confirm the datasource is configured (Settings → Data Sources) and try a wider time range |

## How to Get API Credentials

1. Go to [developer.qingping.co/personal/permissionApply](https://developer.qingping.co/personal/permissionApply)
2. Register or log in with your Qingping account
3. Create a new application to get your **App Key** and **App Secret**
4. Make sure the device you want to monitor is linked to the same account

## Project Structure

```
qingping-poller/
├── docker-compose.yml          # InfluxDB + Grafana + Poller
├── poller/
│   ├── Dockerfile              # Python slim image
│   ├── requirements.txt        # requests, influxdb
│   ├── main.py                 # Single poll cycle logic
│   ├── config.py               # Env var loading and validation
│   ├── qingping_client.py      # Qingping Cloud API client
│   ├── influx_writer.py        # InfluxDB write logic
│   └── scheduler.py            # Continuous loop with graceful shutdown
├── grafana/
│   └── provisioning/
│       └── datasources/
│           └── influxdb.yml    # Auto-provision InfluxDB datasource
├── .env.example                # Template for env vars
├── .gitignore
├── LICENSE
└── README.md
```

## License

MIT
