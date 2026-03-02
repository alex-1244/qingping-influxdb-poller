import base64
import logging
import time

import requests

logger = logging.getLogger(__name__)

OAUTH_URL = "https://oauth.cleargrass.com/oauth2/token"
API_BASE = "https://apis.cleargrass.com"
DEVICES_URL = f"{API_BASE}/v1/apis/devices"
HISTORY_URL = f"{API_BASE}/v1/apis/devices/data"

MAX_RETRIES = 3
BACKOFF_BASE = 2  # seconds
CONNECT_TIMEOUT = 10
READ_TIMEOUT = 30
HISTORY_PAGE_LIMIT = 200
TOKEN_REFRESH_MARGIN = 60  # refresh this many seconds before actual expiry


class QingpingAuthError(Exception):
    pass


class QingpingAPIError(Exception):
    pass


def _unix_ms() -> int:
    """Fresh millisecond timestamp for the Qingping API."""
    return int(time.time() * 1000)


class QingpingClient:
    def __init__(self, app_key: str, app_secret: str):
        self._app_key = app_key
        self._app_secret = app_secret
        self._access_token: str | None = None
        self._token_expiry: float = 0.0

    # ------------------------------------------------------------------
    # Token management
    # ------------------------------------------------------------------

    def _get_access_token(self) -> str:
        if self._access_token and time.time() < self._token_expiry:
            return self._access_token

        logger.debug("Requesting new OAuth token")
        credentials = base64.b64encode(
            f"{self._app_key}:{self._app_secret}".encode()
        ).decode()

        try:
            resp = requests.post(
                OAUTH_URL,
                headers={"Authorization": f"Basic {credentials}"},
                data={
                    "grant_type": "client_credentials",
                    "scope": "device_full_access",
                },
                timeout=(CONNECT_TIMEOUT, READ_TIMEOUT),
            )
            resp.raise_for_status()
        except requests.RequestException as exc:
            raise QingpingAuthError(f"OAuth token request failed: {exc}") from exc

        body = resp.json()
        self._access_token = body["access_token"]
        self._token_expiry = time.time() + body["expires_in"] - TOKEN_REFRESH_MARGIN
        logger.info("OAuth token acquired, expires in %ss", body["expires_in"])
        return self._access_token

    # ------------------------------------------------------------------
    # HTTP helper with retries
    # ------------------------------------------------------------------

    def _request(self, method: str, url: str, **kwargs) -> dict:
        token = self._get_access_token()
        headers = kwargs.pop("headers", {})
        headers["Authorization"] = f"Bearer {token}"

        for attempt in range(1, MAX_RETRIES + 1):
            try:
                logger.debug("%s %s (attempt %d)", method, url, attempt)
                resp = requests.request(
                    method,
                    url,
                    headers=headers,
                    timeout=(CONNECT_TIMEOUT, READ_TIMEOUT),
                    **kwargs,
                )
                resp.raise_for_status()
                return resp.json()
            except requests.RequestException as exc:
                if attempt == MAX_RETRIES:
                    raise QingpingAPIError(
                        f"{method} {url} failed after {MAX_RETRIES} attempts: {exc}"
                    ) from exc
                wait = BACKOFF_BASE**attempt
                logger.warning(
                    "Request failed (attempt %d/%d), retrying in %ds: %s",
                    attempt,
                    MAX_RETRIES,
                    wait,
                    exc,
                )
                time.sleep(wait)

        # unreachable, but keeps the type checker happy
        raise QingpingAPIError("Unexpected retry loop exit")  # pragma: no cover

    # ------------------------------------------------------------------
    # Public API methods
    # ------------------------------------------------------------------

    def get_devices(self) -> list[dict]:
        """Fetch latest data for all devices."""
        data = self._request("GET", DEVICES_URL, params={"timestamp": _unix_ms()})
        devices = data.get("devices", [])
        logger.debug("Fetched %d device(s)", len(devices))
        return devices

    def get_device_history(
        self, mac: str, start_time: int, end_time: int
    ) -> list[dict]:
        """Fetch historical data for a device, handling pagination."""
        all_items: list[dict] = []
        offset = 0

        while True:
            data = self._request(
                "GET",
                HISTORY_URL,
                params={
                    "mac": mac,
                    "start_time": start_time,
                    "end_time": end_time,
                    "timestamp": _unix_ms(),
                    "offset": offset,
                    "limit": HISTORY_PAGE_LIMIT,
                },
            )

            items = data.get("data", [])
            all_items.extend(items)
            total = data.get("total", 0)

            logger.debug(
                "History page: offset=%d, got=%d, total=%d", offset, len(items), total
            )

            offset += HISTORY_PAGE_LIMIT
            if offset >= total:
                break

        logger.info(
            "Fetched %d historical reading(s) for %s", len(all_items), mac
        )
        return all_items
