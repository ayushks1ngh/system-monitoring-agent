# Design Doc: Anomaly Detection & Alerting

**Created:** Thursday, 2026-04-09 08:19 CDT  
**Feature Area:** ANO-1 through ANO-5  
**Phase:** 1 (core detection), 2 (correlation, prediction)  
**References:** [prd.md](../prd.md) | [01-monitoring-data-collection.md](./01-monitoring-data-collection.md)

---

## 1. Overview

The anomaly detection layer sits between data collection and the agent system. It runs at the cluster level (no LLM needed) and produces structured events that feed into the triage agent. The key differentiator: detect anomalies *before* static thresholds are breached.

---

## 2. Detection Pipeline

```
Metric Buffer (from collectors)
       │
       ▼
┌──────────────────────────────────┐
│       Anomaly Detector           │
│                                  │
│  ┌────────────┐ ┌─────────────┐  │
│  │ Threshold  │ │ Statistical │  │
│  │ Detector   │ │ Detector    │  │
│  │ (static)   │ │ (z-score,   │  │
│  │            │ │  EMA, rate) │  │
│  └─────┬──────┘ └──────┬──────┘  │
│        │               │         │
│  ┌─────▼───────────────▼───────┐ │
│  │     Severity Classifier     │ │
│  │  critical / warning / info  │ │
│  └─────────────┬───────────────┘ │
│                │                 │
│  ┌─────────────▼───────────────┐ │
│  │     Deduplication Engine    │ │
│  │  fingerprint-based, 5 min  │ │
│  │  cooldown window            │ │
│  └─────────────┬───────────────┘ │
│                │                 │
│  ┌─────────────▼───────────────┐ │
│  │     Event Emitter           │ │
│  │  → local remediation        │ │
│  │  → upstream (region plane)  │ │
│  └─────────────────────────────┘ │
└──────────────────────────────────┘
```

---

## 3. Detection Methods

### 3.1 Static Threshold Detector (ANO-5 baseline)

Simple but necessary. Catches obvious breaches.

```python
class ThresholdDetector:
    """Check metrics against configured thresholds."""

    def check(self, metric_name: str, value: float, thresholds: dict) -> Optional[Event]:
        critical = thresholds.get(f"{metric_name}.critical")
        warning = thresholds.get(f"{metric_name}.warning")

        if critical and value >= critical:
            return Event(severity="critical", ...)
        if warning and value >= warning:
            return Event(severity="warning", ...)
        return None
```

**Default thresholds (configurable):**

```yaml
# config/thresholds.yaml
thresholds:
  cpu_percent:
    warning: 75.0
    critical: 90.0
  memory_percent:
    warning: 80.0
    critical: 95.0
  disk_percent:
    warning: 80.0
    critical: 90.0
  pod_restart_count:
    warning: 3
    critical: 5
  error_rate_per_min:
    warning: 10
    critical: 50
```

### 3.2 Statistical Anomaly Detector (ANO-1) — the differentiator

Detects anomalies *before* thresholds are hit by comparing current values against recent behavior.

```python
class StatisticalDetector:
    """Detect anomalies using statistical methods on the metric buffer."""

    def __init__(self, z_threshold: float = 3.0, ema_alpha: float = 0.3):
        self.z_threshold = z_threshold
        self.ema_alpha = ema_alpha

    def check_zscore(self, values: list[float]) -> Optional[float]:
        """Z-score: how many std deviations is the latest value from the mean?"""
        if len(values) < 30:  # need enough data
            return None
        mean = statistics.mean(values[:-1])
        stdev = statistics.stdev(values[:-1])
        if stdev == 0:
            return None
        z = (values[-1] - mean) / stdev
        return z if abs(z) >= self.z_threshold else None

    def check_rate_of_change(self, values: list[float], window: int = 6) -> Optional[float]:
        """Detect sudden spikes: rate of change over last N samples."""
        if len(values) < window + 1:
            return None
        recent_avg = statistics.mean(values[-window:])
        prior_avg = statistics.mean(values[-2*window:-window])
        if prior_avg == 0:
            return None
        change_pct = ((recent_avg - prior_avg) / prior_avg) * 100
        return change_pct if abs(change_pct) > 50 else None  # >50% change

    def check_ema_deviation(self, values: list[float]) -> Optional[float]:
        """EMA: detect when current value deviates from exponential moving average."""
        if len(values) < 20:
            return None
        ema = values[0]
        for v in values[1:-1]:
            ema = self.ema_alpha * v + (1 - self.ema_alpha) * ema
        deviation = abs(values[-1] - ema) / max(ema, 1)
        return deviation if deviation > 0.5 else None  # >50% deviation from EMA
```

**Why three methods:**
- Z-score catches values that are statistically unusual
- Rate of change catches sudden spikes even if absolute value is normal
- EMA catches gradual drift that z-score might miss

### 3.3 Predictive Detector (ANO-3) — Phase 2

Linear extrapolation on trending metrics.

```python
class PredictiveDetector:
    """Predict when a metric will breach a threshold."""

    def predict_breach(self, values: list[float], timestamps: list[float],
                       threshold: float) -> Optional[float]:
        """Returns hours until threshold breach, or None if not trending toward it."""
        if len(values) < 60:  # need ~10 min of data
            return None

        # Simple linear regression
        slope, intercept = self._linear_fit(timestamps, values)

        if slope <= 0:  # not increasing toward threshold
            return None

        current = values[-1]
        if current >= threshold:
            return 0  # already breached

        time_to_breach = (threshold - intercept) / slope
        hours_remaining = (time_to_breach - timestamps[-1]) / 3600

        if 0 < hours_remaining < 72:  # only alert if within 3 days
            return round(hours_remaining, 1)
        return None
```

---

## 4. Severity Classification (ANO-5)

```python
class SeverityClassifier:
    """Classify event severity based on detection signals."""

    def classify(self, metric_name: str, value: float, thresholds: dict,
                 z_score: Optional[float] = None,
                 rate_change: Optional[float] = None,
                 hours_to_breach: Optional[float] = None) -> str:

        # Critical: threshold breached OR extreme anomaly
        if value >= thresholds.get(f"{metric_name}.critical", float('inf')):
            return "critical"
        if z_score and abs(z_score) >= 5.0:
            return "critical"

        # Warning: approaching threshold OR moderate anomaly
        if value >= thresholds.get(f"{metric_name}.warning", float('inf')):
            return "warning"
        if z_score and abs(z_score) >= 3.0:
            return "warning"
        if hours_to_breach and hours_to_breach < 24:
            return "warning"

        # Info: notable but not urgent
        if rate_change and abs(rate_change) > 50:
            return "info"
        if hours_to_breach and hours_to_breach < 72:
            return "info"

        return "info"
```

---

## 5. Deduplication (ANO-4)

Prevents alert storms when the same issue triggers multiple signals.

```python
class DeduplicationEngine:
    """Fingerprint-based dedup with cooldown window."""

    def __init__(self, cooldown_seconds: int = 300):  # 5 min cooldown
        self.cooldown = cooldown_seconds
        self.seen: dict[str, float] = {}  # fingerprint → last_emitted_timestamp

    def fingerprint(self, event: Event) -> str:
        """Generate fingerprint from source + category + severity."""
        return f"{event.source.service}:{event.source.pod}:{event.category}:{event.severity}"

    def should_emit(self, event: Event) -> bool:
        fp = self.fingerprint(event)
        now = time.time()
        last = self.seen.get(fp, 0)
        if now - last < self.cooldown:
            return False  # still in cooldown
        self.seen[fp] = now
        return True

    def cleanup(self):
        """Remove expired fingerprints."""
        now = time.time()
        self.seen = {k: v for k, v in self.seen.items() if now - v < self.cooldown * 2}
```

---

## 6. Cross-Service Correlation (ANO-2) — Phase 2

Runs at the region plane level (needs visibility across clusters).

```python
class CorrelationEngine:
    """Correlate anomalies across services using dependency graph."""

    def __init__(self, dependency_graph: dict):
        self.graph = dependency_graph  # loaded from config/services.yaml

    def correlate(self, events: list[Event], window_seconds: int = 300) -> list[CorrelatedIncident]:
        """Group events that share a time window and dependency relationship."""
        incidents = []
        used = set()

        for event in sorted(events, key=lambda e: e.timestamp):
            if event.event_id in used:
                continue

            related = []
            for other in events:
                if other.event_id == event.event_id or other.event_id in used:
                    continue
                if abs(event.timestamp - other.timestamp) > window_seconds:
                    continue
                if self._are_related(event.source.service, other.source.service):
                    related.append(other)
                    used.add(other.event_id)

            if related:
                used.add(event.event_id)
                incidents.append(CorrelatedIncident(
                    primary=event,
                    related=related,
                    probable_root=self._find_root(event, related)
                ))

        return incidents

    def _are_related(self, svc_a: str, svc_b: str) -> bool:
        """Check if two services are connected in the dependency graph."""
        deps_a = self.graph.get(svc_a, {}).get("depends_on", [])
        deps_b = self.graph.get(svc_b, {}).get("depends_on", [])
        return svc_b in deps_a or svc_a in deps_b

    def _find_root(self, primary: Event, related: list[Event]) -> Event:
        """The event on the deepest dependency is likely the root cause."""
        all_events = [primary] + related
        # Sort by dependency depth — deepest dependency = most likely root
        return min(all_events, key=lambda e: self._dep_depth(e.source.service))

    def _dep_depth(self, service: str) -> int:
        """How deep is this service in the dependency tree? Leaf = 0."""
        deps = self.graph.get(service, {}).get("depends_on", [])
        if not deps:
            return 0
        return 1 + max(self._dep_depth(d) for d in deps)
```

**Dependency graph config:**

```yaml
# config/services.yaml
services:
  api-gateway:
    depends_on: [payment-service, user-service]
  payment-service:
    depends_on: [postgres-primary, redis-cache]
  user-service:
    depends_on: [postgres-primary]
  postgres-primary:
    depends_on: []
  redis-cache:
    depends_on: []
```

---

## 7. Output: Event Schema

Every detection produces a structured event (defined in ARD section 3.3):

```python
@dataclass
class Event:
    event_id: str           # uuid
    timestamp: float        # unix timestamp
    source: EventSource     # cluster, region, node, service, pod
    type: str               # "anomaly" | "alert"
    severity: str           # "critical" | "warning" | "info"
    category: str           # "cpu" | "memory" | "disk" | "pod" | etc.
    summary: str            # human-readable description
    metrics: dict           # current_value, threshold, baseline, z_score, etc.
    context: dict           # recent_deployments, related_events
    detection_method: str   # "threshold" | "zscore" | "rate_change" | "ema" | "prediction"
```

---

## 8. Performance Targets

| Metric | Target |
|---|---|
| Detection latency (threshold) | < 1 second from metric collection |
| Detection latency (statistical) | < 5 seconds (needs buffer history) |
| Memory overhead per metric | ~100 bytes × 300 points = 30KB |
| Max metrics tracked per node | 500 (system + k8s + docker) |
| Total memory for detection | < 20MB per cluster agent |
| Dedup effectiveness | > 80% reduction in duplicate alerts |
