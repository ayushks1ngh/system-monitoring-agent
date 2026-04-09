"""Cross-cluster correlation engine."""

import time
import logging
from dataclasses import dataclass, field
from models import Event
from config_loader import load_services_graph

logger = logging.getLogger("sma.correlator")


@dataclass
class CorrelatedIncident:
    primary: Event
    related: list[Event] = field(default_factory=list)
    probable_root: Event = None
    incident_id: str = ""

    def to_prompt(self) -> str:
        lines = [f"Correlated incident across {1 + len(self.related)} events:"]
        lines.append(f"  Primary: [{self.primary.severity}] {self.primary.summary} "
                     f"(cluster={self.primary.source.cluster})")
        for r in self.related:
            lines.append(f"  Related: [{r.severity}] {r.summary} (cluster={r.source.cluster})")
        if self.probable_root:
            lines.append(f"  Probable root: {self.probable_root.summary}")
        return "\n".join(lines)


class CorrelationEngine:
    """Correlate anomalies across clusters using service dependency graph."""

    def __init__(self):
        self.graph = load_services_graph()

    def correlate(self, events: list[Event], window_seconds: int = 300) -> list[CorrelatedIncident]:
        """Group events that share a time window and dependency relationship."""
        if len(events) < 2:
            return []

        incidents = []
        used = set()
        sorted_events = sorted(events, key=lambda e: e.timestamp)

        for event in sorted_events:
            if event.event_id in used:
                continue

            related = []
            for other in sorted_events:
                if other.event_id == event.event_id or other.event_id in used:
                    continue
                if abs(event.timestamp - other.timestamp) > window_seconds:
                    continue
                # Same category across different clusters, or related services
                if (event.category == other.category and
                        event.source.cluster != other.source.cluster):
                    related.append(other)
                    used.add(other.event_id)
                elif self._are_related(event.source.service, other.source.service):
                    related.append(other)
                    used.add(other.event_id)

            if related:
                used.add(event.event_id)
                all_events = [event] + related
                root = self._find_root(all_events)
                incidents.append(CorrelatedIncident(
                    primary=event, related=related, probable_root=root,
                ))

        if incidents:
            logger.info(f"Correlated {len(incidents)} incidents from {len(events)} events")
        return incidents

    def _are_related(self, svc_a: str, svc_b: str) -> bool:
        if not svc_a or not svc_b or not self.graph:
            return False
        deps_a = self.graph.get(svc_a, {}).get("depends_on", [])
        deps_b = self.graph.get(svc_b, {}).get("depends_on", [])
        return svc_b in deps_a or svc_a in deps_b

    def _find_root(self, events: list[Event]) -> Event:
        """Earliest event with highest severity is likely root."""
        severity_rank = {"critical": 0, "warning": 1, "info": 2}
        return min(events, key=lambda e: (severity_rank.get(e.severity, 3), e.timestamp))
