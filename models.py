"""Shared data models for the system monitoring agent."""

import uuid
import time
from dataclasses import dataclass, field, asdict
import json


@dataclass
class EventSource:
    cluster: str = "local"
    region: str = "local"
    node: str = ""
    service: str = ""
    pod: str = ""


@dataclass
class Event:
    type: str  # anomaly | alert | incident | remediation | resolution
    severity: str  # critical | warning | info
    category: str  # cpu | memory | disk | network | pod | deployment | log_error
    summary: str
    source: EventSource = field(default_factory=EventSource)
    event_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    timestamp: float = field(default_factory=time.time)
    metrics: dict = field(default_factory=dict)
    context: dict = field(default_factory=dict)
    detection_method: str = ""
    remediation: dict = field(default_factory=dict)

    def to_json(self) -> str:
        return json.dumps(asdict(self))

    @classmethod
    def from_json(cls, data: str) -> "Event":
        d = json.loads(data)
        d["source"] = EventSource(**d["source"])
        return cls(**d)

    def to_prompt(self) -> str:
        lines = [
            f"[{self.severity.upper()}] {self.summary}",
            f"Category: {self.category}",
            f"Source: node={self.source.node} service={self.source.service} pod={self.source.pod}",
            f"Detection: {self.detection_method}",
        ]
        if self.metrics:
            lines.append(f"Metrics: {json.dumps(self.metrics)}")
        if self.context:
            lines.append(f"Context: {json.dumps(self.context)}")
        return "\n".join(lines)


@dataclass
class AuditEntry:
    action: str
    target: str
    initiated_by: str
    result: str
    details: str = ""
    incident_id: str = ""
    timestamp: float = field(default_factory=time.time)
