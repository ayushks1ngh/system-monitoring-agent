"""Region client — polls region planes for health and incidents."""

import logging
import os
import requests

logger = logging.getLogger("sma.global.region_client")


class RegionClient:
    """HTTP client for communicating with a region plane."""

    def __init__(self, region_id: str, url: str):
        self.region_id = region_id
        self.url = url.rstrip("/")
        self.connected = False
        self._headers = {}
        key = os.environ.get("SMA_USER_API_KEY", "")
        if key:
            self._headers["X-API-Key"] = key

    def get_health(self) -> dict | None:
        try:
            resp = requests.get(f"{self.url}/api/v1/health", headers=self._headers, timeout=5)
            resp.raise_for_status()
            self.connected = True
            data = resp.json()
            data["region_id"] = self.region_id
            return data
        except requests.RequestException as e:
            self.connected = False
            logger.warning(f"Region {self.region_id} unreachable: {e}")
            return None

    def get_incidents(self, limit: int = 50) -> list:
        try:
            resp = requests.get(f"{self.url}/api/v1/incidents", headers=self._headers, timeout=5)
            resp.raise_for_status()
            self.connected = True
            data = resp.json()
            for inc in data.get("incidents", []):
                inc["region_id"] = self.region_id
            return data.get("incidents", [])
        except requests.RequestException:
            self.connected = False
            return []

    def get_clusters(self) -> dict:
        try:
            resp = requests.get(f"{self.url}/api/v1/clusters", headers=self._headers, timeout=5)
            resp.raise_for_status()
            self.connected = True
            return resp.json().get("clusters", {})
        except requests.RequestException:
            self.connected = False
            return {}

    def push_config(self, config: dict) -> bool:
        try:
            resp = requests.post(f"{self.url}/api/v1/config/update", json=config, headers=self._headers, timeout=5)
            resp.raise_for_status()
            return True
        except requests.RequestException as e:
            logger.warning(f"Config push to {self.region_id} failed: {e}")
            return False
