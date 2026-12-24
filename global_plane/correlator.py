"""Cross-region correlator — detects incidents spanning multiple regions."""

import time
import logging
from dataclasses import dataclass, field

logger = logging.getLogger("sma.global.correlator")


@dataclass
class GlobalIncident:
    incident_id: str
    summary: str
    severity: str
    regions_affected: list[str] = field(default_factory=list)
    events: list[dict] = field(default_factory=list)
    probable_cause: str = ""
    timestamp: float = field(default_factory=time.time)

    def to_prompt(self) -> str:
        lines = [
            f"Cross-region incident: {self.summary}",
            f"Severity: {self.severity}",
            f"Regions affected: {', '.join(self.regions_affected)}",
        ]
        for ev in self.events[:10]:
            lines.append(f"  [{ev.get('region_id', '?')}] {ev.get('summary', '')}")
        return "\n".join(lines)


class CrossRegionCorrelator:
    """Detect incidents that span multiple regions."""

    def __init__(self, window_seconds: int = 600):
        self.window = window_seconds
        self._recent: list[dict] = []
        self._global_incidents: list[GlobalIncident] = []
        self._seen: set[tuple] = set()
        self._correlated: set[tuple] = set()

    @staticmethod
    def _key(inc: dict) -> tuple:
        return inc.get("region_id"), inc.get("id") or inc.get("summary")

    def ingest(self, region_id: str, incidents: list[dict]):
        """Add region incidents. Regions are polled, so ones already seen are ignored."""
        now = time.time()
        for inc in incidents:
            inc = {**inc, "region_id": region_id}
            if self._key(inc) not in self._seen:
                self._seen.add(self._key(inc))
                self._recent.append({**inc, "ingested_at": now})
        self._recent = [r for r in self._recent if now - r["ingested_at"] < self.window]

    def correlate(self) -> list[GlobalIncident]:
        """Group similar uncorrelated incidents from different regions. Returns new global ones."""
        new_globals = []
        for inc in list(self._recent):
            if self._key(inc) in self._correlated:
                continue
            existing = next((g for g in reversed(self._global_incidents)
                             if time.time() - g.timestamp < self.window and self._related(inc, g.events[0])), None)
            if existing:
                existing.events.append(inc)
                existing.regions_affected = sorted({e["region_id"] for e in existing.events})
                self._correlated.add(self._key(inc))
                continue
            related = [o for o in self._recent
                       if self._key(o) not in self._correlated
                       and o["region_id"] != inc["region_id"] and self._related(inc, o)]
            if not related:
                continue
            events = [inc] + related
            self._correlated.update(self._key(e) for e in events)
            gi = GlobalIncident(
                incident_id=f"global-{int(time.time())}-{len(self._global_incidents)}",
                summary=f"Cross-region: {inc.get('summary', 'unknown')}",
                severity=inc.get("severity", "warning"),
                regions_affected=sorted({e["region_id"] for e in events}),
                events=events,
            )
            new_globals.append(gi)
            self._global_incidents.append(gi)
        return new_globals

    def _related(self, a: dict, b: dict) -> bool:
        return a.get("severity") == b.get("severity") and \
            self._similar(a.get("summary", ""), b.get("summary", ""))

    def get_recent(self, limit: int = 20) -> list[GlobalIncident]:
        return self._global_incidents[-limit:]

    @staticmethod
    def _similar(a: str, b: str) -> bool:
        words_a = set(a.lower().split())
        words_b = set(b.lower().split())
        if not words_a or not words_b:
            return False
        return len(words_a & words_b) / min(len(words_a), len(words_b)) > 0.4
