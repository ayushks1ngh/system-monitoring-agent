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

    def ingest(self, region_id: str, incidents: list[dict]):
        now = time.time()
        for inc in incidents:
            inc["region_id"] = region_id
            inc["ingested_at"] = now
        self._recent.extend(incidents)
        self._recent = [r for r in self._recent if now - r.get("ingested_at", 0) < self.window]

    def correlate(self) -> list[GlobalIncident]:
        if len(self._recent) < 2:
            return []

        new_globals = []
        used = set()

        for i, inc in enumerate(self._recent):
            if i in used:
                continue
            related = []
            for j, other in enumerate(self._recent):
                if j <= i or j in used:
                    continue
                if inc.get("region_id") == other.get("region_id"):
                    continue
                if (inc.get("severity") == other.get("severity") and
                        self._similar(inc.get("summary", ""), other.get("summary", ""))):
                    related.append(other)
                    used.add(j)

            if related:
                used.add(i)
                all_events = [inc] + related
                regions = list(set(e.get("region_id", "?") for e in all_events))
                gi = GlobalIncident(
                    incident_id=f"global-{int(time.time())}-{len(self._global_incidents)}",
                    summary=f"Cross-region: {inc.get('summary', 'unknown')}",
                    severity=inc.get("severity", "warning"),
                    regions_affected=regions,
                    events=all_events,
                )
                new_globals.append(gi)
                self._global_incidents.append(gi)

        return new_globals

    def get_recent(self, limit: int = 20) -> list[GlobalIncident]:
        return self._global_incidents[-limit:]

    @staticmethod
    def _similar(a: str, b: str) -> bool:
        words_a = set(a.lower().split())
        words_b = set(b.lower().split())
        if not words_a or not words_b:
            return False
        return len(words_a & words_b) / min(len(words_a), len(words_b)) > 0.4
