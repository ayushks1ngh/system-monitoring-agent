"""Workload collectors: turn unhealthy pods and containers into events.

Each cluster agent watches only its own node, so the load on the Kubernetes API stays flat as
clusters grow. A collector that fails is logged and skipped; node metrics keep flowing.
"""

import logging
import os
import socket
import time
from collections import deque

from config_loader import load_collectors_config
from models import Event, EventSource

logger = logging.getLogger("sma.collectors")

RESTART_WINDOW = 3600  # count restarts within the last hour, not over the pod's lifetime
REPEAT_AFTER = 300
BAD_WAITING = {
    "CrashLoopBackOff": "critical",
    "ImagePullBackOff": "warning",
    "ErrImagePull": "warning",
    "CreateContainerConfigError": "warning",
    "CreateContainerError": "warning",
}


def enabled(name: str) -> bool:
    """SMA_COLLECT_KUBERNETES / SMA_COLLECT_DOCKER override config/collectors.yaml."""
    override = os.environ.get(f"SMA_COLLECT_{name.upper()}", "")
    if override:
        return override.lower() in ("1", "true", "yes")
    return bool(load_collectors_config().get(name, {}).get("enabled"))


class RestartTracker:
    """Counts restarts per workload inside a sliding window."""

    def __init__(self):
        self._last: dict[str, int] = {}
        self._times: dict[str, deque] = {}

    def recent(self, key: str, total: int, now: float) -> int:
        times = self._times.setdefault(key, deque())
        times.extend([now] * min(max(total - self._last.get(key, total), 0), 100))
        self._last[key] = total
        while times and now - times[0] > RESTART_WINDOW:
            times.popleft()
        return len(times)

    def keep_only(self, keys: set[str]):
        for key in set(self._last) - keys:
            del self._last[key], self._times[key]


class WorkloadCollector:
    category = ""

    def __init__(self):
        self.restarts = RestartTracker()
        self._sent: dict[tuple, float] = {}

    def collect(self, thresholds: dict) -> list[Event]:
        """Return new problems, repeating an ongoing one at most every five minutes."""
        now = time.time()
        self._sent = {k: t for k, t in self._sent.items() if now - t < REPEAT_AFTER}
        events = []
        for event in self.find(thresholds, now):
            key = (event.source.pod, event.metrics["metric"], event.severity)
            if key not in self._sent:
                self._sent[key] = now
                events.append(event)
        return events

    def find(self, thresholds: dict, now: float) -> list[Event]:
        raise NotImplementedError

    def restart_event(self, name, service, key, total, thresholds, now) -> Event | None:
        count = self.restarts.recent(key, total, now)
        for severity in ("critical", "warning"):
            limit = thresholds.get(f"pod_restart_count.{severity}")
            if limit and count >= limit:
                return self.event(name, service, severity, "restarts",
                                  f"{name} restarted {count} times in the last hour", count)
        return None

    def event(self, name, service, severity, metric, summary, value=1) -> Event:
        return Event(type="anomaly", severity=severity, category=self.category, summary=summary,
                     detection_method="state", metrics={"metric": metric, "current_value": value},
                     source=EventSource(node=os.environ.get("NODE_NAME") or socket.gethostname(),
                                        service=service, pod=name))


class KubernetesCollector(WorkloadCollector):
    category = "pod"

    def __init__(self, api=None):
        super().__init__()
        if api is None:
            from kubernetes import client, config
            try:
                config.load_incluster_config()
            except config.ConfigException:
                config.load_kube_config()
            api = client.CoreV1Api()
        self.api = api
        node = os.environ.get("NODE_NAME", "")
        self.selector = {"field_selector": f"spec.nodeName={node}"} if node else {}
        self.namespaces = set(load_collectors_config().get("kubernetes", {}).get("namespaces") or [])

    def find(self, thresholds, now):
        events, seen = [], set()
        for pod in self.api.list_pod_for_all_namespaces(_request_timeout=10, **self.selector).items:
            if self.namespaces and pod.metadata.namespace not in self.namespaces:
                continue
            name = f"{pod.metadata.namespace}/{pod.metadata.name}"
            labels = pod.metadata.labels or {}
            service = labels.get("app.kubernetes.io/name") or labels.get("app") or ""
            seen.add(pod.metadata.uid)
            statuses = (pod.status.init_container_statuses or []) + (pod.status.container_statuses or [])
            for cs in statuses:
                waiting = cs.state.waiting if cs.state else None
                if waiting and waiting.reason in BAD_WAITING:
                    events.append(self.event(name, service, BAD_WAITING[waiting.reason], waiting.reason,
                                             f"{name} container {cs.name} is in {waiting.reason}"))
                last = cs.last_state.terminated if cs.last_state else None
                if last and last.reason == "OOMKilled" and last.finished_at and \
                        now - last.finished_at.timestamp() < REPEAT_AFTER:
                    events.append(self.event(name, service, "warning", "OOMKilled",
                                             f"{name} container {cs.name} was OOMKilled"))
            total = sum(cs.restart_count for cs in statuses)
            events.append(self.restart_event(name, service, pod.metadata.uid, total, thresholds, now))
        self.restarts.keep_only(seen)
        return [e for e in events if e]


class DockerCollector(WorkloadCollector):
    category = "container"

    def __init__(self, client=None):
        super().__init__()
        if client is None:
            import docker
            client = docker.from_env(timeout=10)
        self.client = client

    def find(self, thresholds, now):
        events, seen = [], set()
        for c in self.client.containers.list(all=True, ignore_removed=True):
            seen.add(c.id)
            state = c.attrs.get("State", {})
            service = (c.attrs.get("Config", {}).get("Labels") or {}).get("com.docker.compose.service", "")
            if state.get("Status") == "restarting":
                events.append(self.event(c.name, service, "critical", "restarting",
                                         f"container {c.name} is in a restart loop"))
            elif (state.get("Health") or {}).get("Status") == "unhealthy":
                events.append(self.event(c.name, service, "warning", "unhealthy",
                                         f"container {c.name} is unhealthy"))
            events.append(self.restart_event(c.name, service, c.id, c.attrs.get("RestartCount", 0),
                                             thresholds, now))
        self.restarts.keep_only(seen)
        return [e for e in events if e]


class WorkloadCollectors:
    """Runs the enabled collectors, reconnecting to any that are not available yet."""

    def __init__(self):
        kinds = {"kubernetes": KubernetesCollector, "docker": DockerCollector}
        self._kinds = {name: kind for name, kind in kinds.items() if enabled(name)}
        self._active: dict[str, WorkloadCollector] = {}

    def collect(self, thresholds: dict) -> list[Event]:
        events = []
        for name, kind in self._kinds.items():
            try:
                if name not in self._active:
                    self._active[name] = kind()
                events += self._active[name].collect(thresholds)
            except Exception as e:
                logger.warning(f"{name} collector failed: {e}")
        return events
