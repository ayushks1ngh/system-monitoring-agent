# Design Doc: Distributed Operation

**Created:** Thursday, 2026-04-09 08:19 CDT  
**Feature Area:** DIS-1 through DIS-6  
**Phase:** 1 (single cluster), 3 (multi-cluster), 4 (multi-region)  
**References:** [prd.md](../prd.md) | [ard.md](../ard.md)

---

## 1. Overview

The system scales from a single-cluster Docker Compose setup to a globally distributed multi-region fleet. Each tier (cluster, region, global) is self-sufficient and degrades gracefully when upstream is unavailable.

---

## 2. Deployment Modes

```
Mode 1: Single Cluster (Phase 1)
┌─────────────────────────┐
│  All-in-one process     │
│  Collectors + Agents +  │
│  CLI interface           │
│  (Docker Compose)       │
└─────────────────────────┘

Mode 2: Multi-Cluster (Phase 3)
┌──────────┐ ┌──────────┐ ┌──────────┐
│ Cluster  │ │ Cluster  │ │ Cluster  │
│ Agent    │ │ Agent    │ │ Agent    │
└────┬─────┘ └────┬─────┘ └────┬─────┘
     │ gRPC       │ gRPC       │ gRPC
     └────────────┼────────────┘
                  │
           ┌──────▼──────┐
           │ Region Plane│
           └─────────────┘

Mode 3: Multi-Region (Phase 4)
     Region A        Region B        Region C
  ┌───────────┐  ┌───────────┐  ┌───────────┐
  │ Clusters  │  │ Clusters  │  │ Clusters  │
  │ + Region  │  │ + Region  │  │ + Region  │
  │   Plane   │  │   Plane   │  │   Plane   │
  └─────┬─────┘  └─────┬─────┘  └─────┬─────┘
        │ NATS          │ NATS         │ NATS
        └───────────────┼──────────────┘
                        │
                 ┌──────▼──────┐
                 │ Global Plane│
                 └─────────────┘
```

---

## 3. Cluster Agent (DIS-1) — Phase 1/3

### 3.1 Process Architecture

```python
class ClusterAgent:
    """Lightweight edge agent — runs per cluster."""

    def __init__(self, config: ClusterConfig):
        self.collectors = CollectorManager(config.collectors)
        self.detector = AnomalyDetector(config.thresholds)
        self.dedup = DeduplicationEngine(cooldown_seconds=300)
        self.local_remediator = LocalRemediator(config.approved_actions)
        self.event_queue = LocalEventQueue(db_path="events.db")  # SQLite
        self.upstream = None  # gRPC client, set when region is available

    async def run(self):
        """Main loop: collect → detect → remediate/emit."""
        while True:
            metrics = await self.collectors.collect()
            events = self.detector.check(metrics)

            for event in events:
                if not self.dedup.should_emit(event):
                    continue

                # Auto-remediate if approved
                if self.local_remediator.can_handle(event):
                    result = await self.local_remediator.execute(event)
                    event.remediation = result

                # Queue for upstream
                self.event_queue.push(event)

            # Flush queue to region (if connected)
            if self.upstream and self.upstream.connected:
                await self.upstream.flush(self.event_queue)

            await asyncio.sleep(self.config.poll_interval)
```

### 3.2 Local Event Queue (DIS-4 — offline resilience)

```python
class LocalEventQueue:
    """SQLite-backed queue for offline buffering."""

    def __init__(self, db_path: str = "events.db", max_age_hours: int = 24):
        self.db = sqlite3.connect(db_path)
        self.max_age_hours = max_age_hours
        self._init_table()

    def _init_table(self):
        self.db.execute("""
            CREATE TABLE IF NOT EXISTS events (
                event_id TEXT PRIMARY KEY,
                timestamp REAL,
                payload TEXT,
                sent INTEGER DEFAULT 0
            )
        """)

    def push(self, event: Event):
        self.db.execute(
            "INSERT OR IGNORE INTO events (event_id, timestamp, payload) VALUES (?, ?, ?)",
            (event.event_id, event.timestamp, event.to_json())
        )
        self.db.commit()

    def pending(self, limit: int = 100) -> list[Event]:
        rows = self.db.execute(
            "SELECT payload FROM events WHERE sent = 0 ORDER BY timestamp LIMIT ?",
            (limit,)
        ).fetchall()
        return [Event.from_json(r[0]) for r in rows]

    def mark_sent(self, event_ids: list[str]):
        self.db.executemany(
            "UPDATE events SET sent = 1 WHERE event_id = ?",
            [(eid,) for eid in event_ids]
        )
        self.db.commit()

    def cleanup(self):
        """Remove events older than max_age_hours."""
        cutoff = time.time() - (self.max_age_hours * 3600)
        self.db.execute("DELETE FROM events WHERE timestamp < ?", (cutoff,))
        self.db.commit()
```

### 3.3 Kubernetes Deployment

```yaml
# helm/cluster-agent/templates/daemonset.yaml
apiVersion: apps/v1
kind: DaemonSet
metadata:
  name: sma-cluster-agent
spec:
  selector:
    matchLabels:
      app: sma-cluster-agent
  template:
    spec:
      serviceAccountName: sma-cluster-agent
      containers:
        - name: agent
          image: sma/cluster-agent:latest
          resources:
            limits:
              memory: 128Mi
              cpu: 100m
          env:
            - name: REGION_ENDPOINT
              value: "region-plane.sma.svc:50051"
            - name: CLUSTER_ID
              valueFrom:
                fieldRef:
                  fieldPath: metadata.name
          volumeMounts:
            - name: docker-sock
              mountPath: /var/run/docker.sock
              readOnly: true
      volumes:
        - name: docker-sock
          hostPath:
            path: /var/run/docker.sock
---
# RBAC: read-only access to k8s API
apiVersion: rbac.authorization.k8s.io/v1
kind: ClusterRole
metadata:
  name: sma-cluster-agent
rules:
  - apiGroups: [""]
    resources: ["pods", "events", "nodes", "services"]
    verbs: ["get", "list", "watch"]
  - apiGroups: ["apps"]
    resources: ["deployments", "replicasets"]
    verbs: ["get", "list", "watch"]
  - apiGroups: ["autoscaling"]
    resources: ["horizontalpodautoscalers"]
    verbs: ["get", "list", "watch"]
  - apiGroups: ["metrics.k8s.io"]
    resources: ["pods", "nodes"]
    verbs: ["get", "list"]
  # Remediation: limited write access
  - apiGroups: [""]
    resources: ["pods"]
    verbs: ["delete"]  # restart pod only
  - apiGroups: ["apps"]
    resources: ["deployments/scale"]
    verbs: ["patch"]
```

---

## 4. Region Plane (DIS-2) — Phase 3

### 4.1 Process Architecture

```python
class RegionPlane:
    """Aggregates clusters, runs full agent system."""

    def __init__(self, config: RegionConfig):
        # gRPC server for cluster agents
        self.grpc_server = ClusterGRPCServer(port=50051)

        # Event aggregation
        self.aggregator = EventAggregator()
        self.correlator = CorrelationEngine(config.service_graph)

        # Strands agents
        self.triage = Agent(system_prompt=TRIAGE_PROMPT, tools=[...])
        self.diagnostics = Agent(system_prompt=DIAGNOSTICS_PROMPT, tools=[...])
        self.remediation = Agent(system_prompt=REMEDIATION_PROMPT, tools=[...],
                                  plugins=[SafetyHandler(), AuditLogger()])

        # Upstream to global
        self.nats_client = NATSClient(config.nats_url)

        # State
        self.db = PostgresClient(config.postgres_url)
        self.redis = RedisClient(config.redis_url)

    async def run(self):
        await asyncio.gather(
            self.grpc_server.serve(self.on_cluster_event),
            self.process_events(),
            self.publish_summaries(),
            self.listen_config_updates(),
        )

    async def on_cluster_event(self, event: Event):
        """Receive event from cluster agent."""
        self.aggregator.ingest(event)

    async def process_events(self):
        """Main processing loop."""
        while True:
            events = self.aggregator.drain()
            if not events:
                await asyncio.sleep(1)
                continue

            # Correlate across clusters
            correlated = self.correlator.correlate(events)

            for incident in correlated:
                # Triage
                triage_result = self.triage(incident.to_prompt())
                # Investigate if needed
                if triage_result.needs_investigation:
                    rca = self.diagnostics(incident.to_prompt())
                    # Remediate if actionable
                    if rca.actionable:
                        self.remediation(rca.to_prompt())

                # Store
                await self.db.save_incident(incident)

    async def publish_summaries(self):
        """Periodically publish health summary to global plane."""
        while True:
            summary = await self.db.get_health_summary()
            await self.nats_client.publish(
                f"events.{self.config.region_id}.health", summary
            )
            await asyncio.sleep(60)

    async def listen_config_updates(self):
        """Listen for config push-down from global plane."""
        async for msg in self.nats_client.subscribe("config.global.push"):
            config = json.loads(msg.data)
            self.apply_config(config)
            # Push to cluster agents
            await self.grpc_server.push_config_to_clusters(config)
```

---

## 5. Global Plane (DIS-3) — Phase 4

### 5.1 Process Architecture

```python
class GlobalPlane:
    """Cross-region correlation, dashboard, config management."""

    def __init__(self, config: GlobalConfig):
        self.nats_client = NATSClient(config.nats_url)
        self.cross_region_correlator = CrossRegionCorrelator()
        self.api_server = APIServer(port=8080)
        self.db = PostgresClient(config.postgres_url)

        # Global agents
        self.capacity_agent = Agent(system_prompt=CAPACITY_PROMPT, tools=[...])
        self.postmortem_agent = Agent(system_prompt=POSTMORTEM_PROMPT, tools=[...])
        self.chat_agent = Agent(
            system_prompt=CHAT_PROMPT,
            tools=[query_region, get_global_health, investigate, get_capacity_forecast],
            conversation_manager=SlidingWindowConversationManager(window_size=20)
        )

    async def run(self):
        await asyncio.gather(
            self.consume_region_events(),
            self.api_server.serve(),
        )

    async def consume_region_events(self):
        """Consume events from all regions via NATS."""
        async for msg in self.nats_client.subscribe("events.*.incident"):
            event = json.loads(msg.data)
            region = msg.subject.split(".")[1]

            # Cross-region correlation
            correlated = self.cross_region_correlator.check(region, event)
            if correlated:
                # Multi-region incident detected
                await self.db.save_global_incident(correlated)
                # Notify
                await self.notify_global_oncall(correlated)
```

---

## 6. Config Push-Down (DIS-6)

```
Global config update (via API or CLI)
       │
       ▼
Global Plane
  │ 1. Save to global Postgres (versioned)
  │ 2. Publish to NATS: config.global.push
  │
  ▼
Region Plane (each region)
  │ 1. Receive config
  │ 2. Merge with regional overrides
  │ 3. Save to regional Postgres
  │ 4. Push to cluster agents via gRPC
  │
  ▼
Cluster Agent (each cluster)
  │ 1. Receive config
  │ 2. Update thresholds, approved actions
  │ 3. ACK back to region
```

**Config versioning:**

```python
@dataclass
class ConfigVersion:
    version: int
    timestamp: str
    config: dict
    pushed_by: str  # "global" | "region:us-east-1" | "manual"

    # Regions can override specific keys
    # Cluster agents always use: merge(global, regional_override)
```

---

## 7. Data Locality (DIS-5)

| Data | Stays at | Propagates to | Format |
|---|---|---|---|
| Raw metrics (CPU, memory, etc.) | Cluster | Never leaves | In-memory buffer |
| Structured events (anomalies) | Cluster → Region | Region | Event schema (JSON) |
| Investigation results | Region | Global (summary only) | Incident record |
| Incident summaries | Region → Global | Global | Summary JSON |
| Config/thresholds | Global → Region → Cluster | All tiers (down) | Config YAML |
| Audit logs | Region | Never leaves | PostgreSQL rows |

---

## 8. Failure Mode Handling

```python
class ConnectionManager:
    """Manages upstream connectivity with automatic fallback."""

    def __init__(self, upstream_url: str):
        self.url = upstream_url
        self.connected = False
        self.retry_interval = 5  # seconds
        self.max_retry_interval = 300  # 5 min cap

    async def maintain_connection(self):
        """Reconnect loop with exponential backoff."""
        while True:
            try:
                await self.connect()
                self.connected = True
                self.retry_interval = 5  # reset on success
                await self.wait_for_disconnect()
            except ConnectionError:
                self.connected = False
                logger.warning(f"Upstream {self.url} unreachable. "
                              f"Retrying in {self.retry_interval}s. "
                              f"Events queued locally.")
                await asyncio.sleep(self.retry_interval)
                self.retry_interval = min(self.retry_interval * 2, self.max_retry_interval)

    async def on_reconnect(self):
        """Replay queued events on reconnect."""
        pending = self.local_queue.pending()
        for batch in chunked(pending, 50):
            await self.send_batch(batch)
            self.local_queue.mark_sent([e.event_id for e in batch])
        logger.info(f"Replayed {len(pending)} queued events to {self.url}")
```

---

## 9. Single Cluster Mode (Phase 1 Simplification)

In Phase 1, everything runs in one process — no gRPC, no NATS, no separate tiers:

```python
class SingleClusterAgent:
    """All-in-one mode for Phase 1. Collectors + agents + CLI in one process."""

    def __init__(self, config_path: str):
        config = load_config(config_path)

        # Collectors (same as cluster agent)
        self.collectors = CollectorManager(config.collectors)
        self.detector = AnomalyDetector(config.thresholds)

        # Agents (same as region plane, but local)
        self.triage = Agent(system_prompt=TRIAGE_PROMPT, tools=[...])
        self.diagnostics = Agent(system_prompt=DIAGNOSTICS_PROMPT, tools=[...])
        self.remediation = Agent(system_prompt=REMEDIATION_PROMPT, tools=[...],
                                  plugins=[SafetyHandler(), AuditLogger()])

        # User interface
        self.chat = Agent(
            system_prompt=CHAT_PROMPT,
            tools=[investigate, remediate, get_health_summary],
            conversation_manager=SlidingWindowConversationManager(window_size=20)
        )

    async def run(self):
        # Start collectors in background
        asyncio.create_task(self.collection_loop())
        # Start CLI chat
        await self.cli_loop()
```

This means Phase 1 code directly evolves into the cluster agent + region plane in Phase 3 — no rewrite needed.
