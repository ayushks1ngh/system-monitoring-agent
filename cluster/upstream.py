"""Upstream client — streams events from cluster agent to region plane over HTTP."""

import json
import time
import logging
import requests
import threading
from models import Event

logger = logging.getLogger("sma.upstream")


class UpstreamClient:
    """Sends events to the region plane. Handles reconnection and replay."""

    def __init__(self, region_url: str, cluster_id: str):
        self.region_url = region_url.rstrip("/")
        self.cluster_id = cluster_id
        self.connected = False
        self._retry_interval = 5
        self._max_retry = 300
        self._api_key = os.environ.get("SMA_CLUSTER_API_KEY", "")

    def _headers(self) -> dict:
        h = {"Content-Type": "application/json"}
        if self._api_key:
            h["X-API-Key"] = self._api_key
        return h

    def _request(self, method, path, **kwargs):
        """HTTP request with retry."""
        kwargs.setdefault("timeout", 5)
        kwargs.setdefault("headers", self._headers())
        url = f"{self.region_url}{path}"
        last_err = None
        for attempt in range(3):
            try:
                resp = getattr(requests, method)(url, **kwargs)
                resp.raise_for_status()
                self.connected = True
                self._retry_interval = 5
                return resp
            except requests.RequestException as e:
                last_err = e
                self.connected = False
                if attempt < 2:
                    time.sleep(min(self._retry_interval * (attempt + 1), 30))
        logger.warning(f"Request failed after 3 attempts: {path}: {last_err}")
        return None

    def send_event(self, event: Event) -> bool:
        resp = self._request("post", "/api/v1/events",
                             json={"cluster_id": self.cluster_id, "event": json.loads(event.to_json())})
        return resp is not None

    def send_batch(self, events: list[Event]) -> list[str]:
        payload = {"cluster_id": self.cluster_id, "events": [json.loads(e.to_json()) for e in events]}
        resp = self._request("post", "/api/v1/events/batch", json=payload, timeout=10)
        return [e.event_id for e in events] if resp else []

    def heartbeat(self, status: str = "healthy", pending_events: int = 0) -> bool:
        resp = self._request("post", "/api/v1/heartbeat", json={
            "cluster_id": self.cluster_id, "timestamp": time.time(),
            "status": status, "pending_events": pending_events,
        })
        return resp is not None

    def get_config(self, current_version: int = 0) -> dict | None:
        resp = self._request("get", "/api/v1/config",
                             params={"cluster_id": self.cluster_id, "version": current_version})
        if not resp:
            return None
        data = resp.json()
        return data if data.get("version", 0) > current_version else None
