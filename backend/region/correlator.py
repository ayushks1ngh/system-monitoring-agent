"""Cross-cluster correlation engine."""

import logging
import time
from dataclasses import asdict, dataclass, field
from models import Event, EventSource
from config_loader import load_services_graph

logger = logging.getLogger("sma.correlator")


@dataclass
class CorrelatedIncident:
    primary: Event
    related: list[Event] = field(default_factory=list)
    probable_root: Event = None
    incident_id: str = ""
    alerted: bool = False
    analysis: str = ""
    last_seen: float = field(default_factory=time.time)
    closed_by: str = ""  # set by the API; the event loop then removes the incident

    @property
    def severity(self) -> str:
        return "critical" if any(e.severity == "critical" for e in [self.primary] + self.related) else "warning"

    def to_dict(self) -> dict:
        return {"incident_id": self.incident_id, "analysis": self.analysis, "events": [asdict(e) for e in [self.primary] + self.related],
                "root_event_id": self.probable_root.event_id if self.probable_root else ""}

    @classmethod
    def from_dict(cls, data: dict) -> "CorrelatedIncident":
        events = [Event(**{**e, "source": EventSource(**e["source"])}) for e in data["events"]]
        root = next((e for e in events if e.event_id == data.get("root_event_id")), None)
        return cls(primary=events[0], related=events[1:], probable_root=root,
                   incident_id=data["incident_id"], alerted=True,
                   analysis=data.get("analysis", ""))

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

    def absorb(self, events: list[Event], incidents: list[CorrelatedIncident],
               window_seconds: int = 300) -> list[CorrelatedIncident]:
        """Fold critical/warning events into incidents, appending new ones to `incidents`.

        An event joins an incident when it is related and close in time, only refreshes it when it
        repeats an event already recorded there, and otherwise opens a new incident.
        Returns the incidents that were created or changed.
        """
        changed: list[CorrelatedIncident] = []
        for event in sorted(events, key=lambda e: e.timestamp):
            if event.severity not in ("critical", "warning"):
                continue
            target = None
            repeat = False
            for inc in reversed(incidents):
                if inc.closed_by:
                    continue
                members = [inc.primary] + inc.related
                if any(self._is_repeat(event, m) for m in members):
                    if event.severity == "critical" and inc.severity != "critical":
                        target = inc  # same problem got worse: record it on the same incident
                        break
                    inc.last_seen = time.time()
                    repeat = True
                    break
                if target is None and any(self._matches(event, m, window_seconds) for m in members):
                    target = inc
            if repeat:
                continue
            if target is None:
                target = CorrelatedIncident(primary=event, incident_id=event.event_id)
                incidents.append(target)
            else:
                target.related.append(event)
                target.last_seen = time.time()
                target.probable_root = self._find_root([target.primary] + target.related)
            if not any(c is target for c in changed):
                changed.append(target)
        return changed

    @staticmethod
    def expire(incidents: list[CorrelatedIncident], quiet_seconds: int = 3600) -> list[CorrelatedIncident]:
        """Remove and return incidents that a person closed or that had no events for a while.

        Agents re-send an ongoing anomaly every 5 minutes, so an hour of silence means it is over.
        """
        cutoff = time.time() - quiet_seconds
        old = [i for i in incidents if i.closed_by or i.last_seen < cutoff]
        incidents[:] = [i for i in incidents if not any(i is o for o in old)]
        return old

    @staticmethod
    def _is_repeat(a: Event, b: Event) -> bool:
        def key(e):
            return (e.source.cluster, e.source.node, e.source.service, e.source.pod,
                    e.category, e.metrics.get("metric"))
        return a.event_id == b.event_id or key(a) == key(b)

    def _matches(self, a: Event, b: Event, seconds: int) -> bool:
        if abs(a.timestamp - b.timestamp) > seconds:
            return False
        # Two pods failing on different nodes are only one incident if they are the same service
        same_kind = a.category == b.category and (
            a.category not in ("pod", "container") or
            bool(a.source.service) and a.source.service == b.source.service)
        return (same_kind and a.source.cluster != b.source.cluster) or \
            self._are_related(a.source.service, b.source.service)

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
