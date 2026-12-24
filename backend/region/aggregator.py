"""Event aggregator — merges events from multiple cluster agents."""

import time
import threading
import logging
from collections import defaultdict
from models import Event

logger = logging.getLogger("sma.aggregator")


class EventAggregator:
    """Thread-safe event aggregator for the region plane."""

    def __init__(self):
        self._events: list[Event] = []
        self._lock = threading.Lock()
        self._cluster_health: dict[str, dict] = {}

    def ingest(self, cluster_id: str, event: Event):
        """Receive an event from a cluster agent."""
        event.source.cluster = cluster_id
        with self._lock:
            self._events.append(event)

    def ingest_batch(self, cluster_id: str, events: list[Event]):
        for event in events:
            self.ingest(cluster_id, event)

    def drain(self) -> list[Event]:
        """Drain all pending events. Returns them and clears the buffer."""
        with self._lock:
            events = self._events[:]
            self._events.clear()
        return events

    def update_heartbeat(self, cluster_id: str, status: str, pending_events: int):
        with self._lock:
            self._cluster_health[cluster_id] = {
                "status": status,
                "pending_events": pending_events,
                "last_seen": time.time(),
            }

    def get_cluster_health(self) -> dict:
        """Get health status of all known clusters."""
        now = time.time()
        result = {}
        with self._lock:
            known = list(self._cluster_health.items())
        for cid, info in known:
            age = now - info["last_seen"]
            result[cid] = {
                "status": info["status"] if age < 120 else "unreachable",
                "pending_events": info["pending_events"],
                "last_seen_seconds_ago": round(age),
            }
        return result

    def get_all_events(self, limit: int = 100) -> list[Event]:
        """Get recent events without draining."""
        with self._lock:
            return self._events[-limit:]
