# Design Doc: Monitoring & Data Collection

**Created:** Thursday, 2026-04-09 08:19 CDT  
**Feature Area:** MON-1 through MON-9  
**Phase:** 1 (core), 2-3 (extended sources)  
**References:** [prd.md](../prd.md) | [ard.md](../ard.md)

---

## 1. Overview

The data collection layer is the foundation — every other feature depends on it. It runs at the cluster agent level, collecting metrics, logs, and events from infrastructure and shipping structured events upstream.

---

## 2. Collector Architecture

```
┌─────────────────────────────────────────────────┐
│                 Collector Manager                │
│                                                  │
│  ┌────────────┐ ┌────────────┐ ┌──────────────┐ │
│  │  System    │ │ Kubernetes │ │   Docker     │ │
│  │  Collector │ │ Collector  │ │   Collector  │ │
│  │  (psutil)  │ │ (k8s API)  │ │   (docker SDK│ │
│  └─────┬──────┘ └─────┬──────┘ └──────┬───────┘ │
│        │               │               │         │
│  ┌─────▼───────────────▼───────────────▼───────┐ │
│  │           Metric Buffer (in-memory)         │ │
│  │           Ring buffer, 5 min window         │ │
│  └─────────────────────┬───────────────────────┘ │
│                        │                         │
│  ┌─────────────────────▼───────────────────────┐ │
│  │         Event Emitter                       │ │
│  │  - threshold check → emit alert event       │ │
│  │  - feed anomaly detector                    │ │
│  │  - stream to region via gRPC                │ │
│  └─────────────────────────────────────────────┘ │
└─────────────────────────────────────────────────┘
```

---

## 3. Collectors Detail

### 3.1 System Collector (MON-1) — P0, Phase 1

**Library:** `psutil`  
**Poll interval:** 10 seconds  
**Metrics collected:**

| Metric | Source | Unit |
|---|---|---|
| cpu_percent | `psutil.cpu_percent(percpu=True)` | % |
| memory_used / memory_total | `psutil.virtual_memory()` | bytes |
| disk_usage per mount | `psutil.disk_usage()` | bytes / % |
| disk_io_read / disk_io_write | `psutil.disk_io_counters()` | bytes/s |
| net_bytes_sent / net_bytes_recv | `psutil.net_io_counters()` | bytes/s |
| load_avg_1m / 5m / 15m | `os.getloadavg()` | float |
| open_file_descriptors | `psutil.Process().num_fds()` | count |

**Strands tool:**

```python
@tool
def get_system_metrics(node: str = "localhost") -> dict:
    """Get current system metrics (CPU, memory, disk, network) for a node."""
    ...
```

### 3.2 Kubernetes Collector (MON-2) — P0, Phase 1

**Library:** `kubernetes` (official Python client)  
**Poll interval:** 15 seconds for metrics, watch stream for events  
**Data collected:**

| Data | K8s API | Notes |
|---|---|---|
| Pod status | `list_namespaced_pod` | phase, conditions, restart count |
| Pod resource usage | Metrics API (`/apis/metrics.k8s.io`) | CPU/memory actual vs requests/limits |
| Events | `list_namespaced_event` (watch) | Warnings, errors, OOMKilled, CrashLoopBackOff |
| HPA state | `list_namespaced_horizontal_pod_autoscaler` | current/desired replicas, scaling events |
| Node conditions | `list_node` | DiskPressure, MemoryPressure, PIDPressure |
| Deployments | `list_namespaced_deployment` | ready replicas, rollout status |

**Strands tools:**

```python
@tool
def get_pod_status(namespace: str = "default", name: str = "") -> dict:
    """Get Kubernetes pod status, conditions, and restart count."""
    ...

@tool
def get_k8s_events(namespace: str = "default", minutes: int = 30) -> list:
    """Get recent Kubernetes events (warnings, errors, scaling)."""
    ...

@tool
def get_deployment_status(namespace: str = "default", name: str = "") -> dict:
    """Get deployment rollout status and replica counts."""
    ...
```

### 3.3 Docker Collector (MON-3) — P0, Phase 1

**Library:** `docker` (Docker SDK for Python)  
**Poll interval:** 15 seconds  
**Data collected:**

| Data | Docker API | Notes |
|---|---|---|
| Container status | `containers.list()` | running, exited, restarting |
| Resource usage | `container.stats(stream=False)` | CPU %, memory usage/limit |
| Restart count | `container.attrs` | RestartCount |
| Health check | `container.attrs["State"]["Health"]` | healthy, unhealthy, starting |

**Strands tool:**

```python
@tool
def get_docker_status(container_name: str = "") -> dict:
    """Get Docker container health, resource usage, and restart count."""
    ...
```

### 3.4 Log Search (MON-5) — P0, Phase 1

**Approach:** Tail local log files + structured search. Extended sources (CloudWatch, ELK, Loki) in Phase 2.

**Phase 1 — Local logs:**

```python
@tool
def search_logs(query: str, source: str = "journald", minutes: int = 30, limit: int = 50) -> list:
    """Search system and application logs for a pattern. Sources: journald, file, k8s."""
    ...
```

- `journald`: via `systemd.journal` Python bindings
- `file`: tail + grep on `/var/log/*` and custom paths from config
- `k8s`: via `read_namespaced_pod_log`

**Phase 2 — Remote log sources:**

```python
@tool
def search_cloudwatch_logs(log_group: str, query: str, minutes: int = 30) -> list:
    """Search AWS CloudWatch Logs using Insights query."""
    ...

@tool
def search_loki_logs(query: str, minutes: int = 30) -> list:
    """Search Grafana Loki logs using LogQL."""
    ...
```

### 3.5 Prometheus/Grafana (MON-4) — P1, Phase 2

```python
@tool
def query_prometheus(promql: str, duration: str = "30m") -> dict:
    """Execute a PromQL query against Prometheus and return results."""
    ...
```

### 3.6 AWS CloudWatch (MON-6) — P1, Phase 2

```python
@tool
def get_cloudwatch_metrics(namespace: str, metric_name: str, dimensions: dict, minutes: int = 30) -> dict:
    """Query AWS CloudWatch metrics (ECS, RDS, Lambda, ALB)."""
    ...
```

### 3.7 CI/CD Status (MON-8) — P1, Phase 2

```python
@tool
def get_pipeline_status(repo: str = "", provider: str = "github_actions") -> dict:
    """Get recent CI/CD pipeline runs and their status."""
    ...
```

### 3.8 Deployment History (MON-9) — P1, Phase 2

```python
@tool
def get_recent_deployments(hours: int = 24) -> list:
    """Get recent deployments and config changes from git and k8s."""
    ...
```

### 3.9 APM Traces (MON-7) — P2, Phase 4

```python
@tool
def get_traces(service: str, minutes: int = 30, provider: str = "xray") -> list:
    """Fetch APM traces for a service (X-Ray, Datadog, New Relic)."""
    ...
```

---

## 4. Metric Buffer

In-memory ring buffer per collector. Serves two purposes:
1. Feed the anomaly detector with recent history (needed for z-score, moving average)
2. Allow the diagnostics agent to query recent metrics without re-polling

```python
class MetricBuffer:
    """Fixed-size ring buffer for time-series metrics."""

    def __init__(self, max_points: int = 300):  # 5 min at 1s, or 50 min at 10s
        self.buffer: deque[tuple[float, dict]] = deque(maxlen=max_points)

    def push(self, timestamp: float, metrics: dict): ...
    def query(self, minutes: int = 5) -> list[tuple[float, dict]]: ...
    def latest(self) -> dict: ...
```

---

## 5. Configuration

```yaml
# config/collectors.yaml
collectors:
  system:
    enabled: true
    interval_seconds: 10
  kubernetes:
    enabled: true
    interval_seconds: 15
    namespaces: ["default", "production", "staging"]  # empty = all
  docker:
    enabled: true
    interval_seconds: 15
  logs:
    enabled: true
    sources:
      - type: journald
      - type: file
        paths: ["/var/log/app/*.log"]
      - type: k8s
        namespaces: ["production"]
  prometheus:
    enabled: false
    url: "http://prometheus:9090"
  cloudwatch:
    enabled: false
    region: "us-east-1"
```

---

## 6. Dependencies

| Package | Version | Purpose |
|---|---|---|
| `psutil` | >=5.9 | System metrics |
| `kubernetes` | >=28.0 | K8s API client |
| `docker` | >=7.0 | Docker SDK |
| `grpcio` | >=1.60 | Event streaming to region |
| `boto3` | >=1.34 | AWS CloudWatch (Phase 2) |
| `requests` | >=2.31 | Prometheus, Loki, GitHub API |
