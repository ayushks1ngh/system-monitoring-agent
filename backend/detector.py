"""Anomaly detection: statistical + threshold-based."""

import time
import statistics
import socket
from collections import deque
from models import Event, EventSource


def fmt(key: str, value: float) -> str:
    return f"{value:.1f}%" if key.endswith("_percent") else f"{value:.2f}"


class MetricBuffer:
    """Ring buffer for time-series metrics."""

    def __init__(self, max_points: int = 300):
        self.buffer: deque[tuple[float, dict]] = deque(maxlen=max_points)

    def push(self, timestamp: float, metrics: dict):
        self.buffer.append((timestamp, metrics))

    def values(self, key: str) -> list[float]:
        return [m.get(key, 0) for _, m in self.buffer if key in m]

    def latest(self) -> dict:
        return self.buffer[-1][1] if self.buffer else {}


class AnomalyDetector:
    """Detect anomalies using thresholds and statistical methods."""

    def __init__(self, thresholds: dict, z_threshold: float = 3.0):
        self.thresholds = thresholds
        self.z_threshold = z_threshold
        self.buffer = MetricBuffer()
        self.dedup: dict[str, float] = {}
        self.dedup_cooldown = 300  # 5 min

    def check(self, metrics: dict) -> list[Event]:
        """Check metrics for anomalies. Returns list of events."""
        now = time.time()
        self.buffer.push(now, metrics)
        events = []

        checks = [
            ("cpu_percent", "cpu"),
            ("memory_percent", "memory"),
            ("disk_percent", "disk"),
            ("load_per_core", "cpu"),
        ]

        for metric_key, category in checks:
            value = metrics.get(metric_key)
            if value is None:
                continue

            event = self._check_metric(metric_key, value, category, now)
            if event and self._should_emit(event, now):
                events.append(event)

        return events

    def _check_metric(self, key: str, value: float, category: str, now: float):
        # Threshold check
        crit = self.thresholds.get(f"{key}.critical")
        warn = self.thresholds.get(f"{key}.warning")

        if crit and value >= crit:
            return self._make_event(key, value, category, "critical", "threshold",
                                     f"{key} at {fmt(key, value)} (critical threshold {fmt(key, crit)})")
        if warn and value >= warn:
            return self._make_event(key, value, category, "warning", "threshold",
                                     f"{key} at {fmt(key, value)} (warning threshold {fmt(key, warn)})")

        # Z-score check (needs history)
        values = self.buffer.values(key)
        if len(values) >= 30:
            mean = statistics.mean(values[:-1])
            stdev = statistics.stdev(values[:-1])
            if stdev > 0:
                z = (value - mean) / stdev
                if abs(z) >= self.z_threshold:
                    severity = "critical" if abs(z) >= 5.0 else "warning"
                    return self._make_event(
                        key, value, category, severity, "zscore",
                        f"{key} anomaly: z-score={z:.1f} (value={fmt(key, value)}, baseline={fmt(key, mean)})"
                    )

        # Predictive check — linear trend extrapolation
        if crit and len(values) >= 60 and value < crit:
            timestamps = [t for t, _ in list(self.buffer.buffer)[-len(values):]]
            if len(timestamps) == len(values):
                hours = self._predict_breach(timestamps, values, crit)
                if hours is not None and 0 < hours < 72:
                    severity = "warning" if hours > 24 else "critical" if hours < 6 else "warning"
                    return self._make_event(
                        key, value, category, severity, "prediction",
                        f"{key} trending: will breach {fmt(key, crit)} in ~{hours:.0f}h (current {fmt(key, value)})"
                    )

        return None

    @staticmethod
    def _predict_breach(timestamps, values, threshold) -> float | None:
        """Simple linear regression to predict hours until threshold breach."""
        n = len(timestamps)
        if n < 2:
            return None
        sum_x = sum(timestamps)
        sum_y = sum(values)
        sum_xy = sum(t * v for t, v in zip(timestamps, values))
        sum_x2 = sum(t * t for t in timestamps)
        denom = n * sum_x2 - sum_x * sum_x
        if denom == 0:
            return None
        slope = (n * sum_xy - sum_x * sum_y) / denom
        intercept = (sum_y - slope * sum_x) / n
        if slope <= 0:
            return None
        breach_time = (threshold - intercept) / slope
        return (breach_time - timestamps[-1]) / 3600

    def _make_event(self, key, value, category, severity, method, summary) -> Event:
        return Event(
            type="anomaly",
            severity=severity,
            category=category,
            summary=summary,
            detection_method=method,
            metrics={"current_value": value, "metric": key},
            source=EventSource(node=socket.gethostname()),
        )

    def _should_emit(self, event: Event, now: float) -> bool:
        fp = f"{event.source.node}:{event.metrics.get('metric')}:{event.severity}"
        last = self.dedup.get(fp, 0)
        if now - last < self.dedup_cooldown:
            return False
        self.dedup[fp] = now
        return True
