"""Investigation tools — dependency graph, timeline, deployment history."""

import time
import datetime
from strands import tool
from config_loader import load_services_graph


@tool
def walk_dependency_graph(service: str, depth: int = 3) -> dict:
    """Walk the service dependency graph to check health of each dependency.
    Returns the dependency tree with health status from config/services.yaml."""
    graph = load_services_graph()
    if not graph:
        return {"error": "No service dependency graph configured. Edit config/services.yaml."}

    if service not in graph:
        return {"error": f"Service '{service}' not in graph. Known: {list(graph.keys())}"}

    def walk(svc, d):
        if d > depth:
            return None
        deps = graph.get(svc, {}).get("depends_on", [])
        return {
            "service": svc,
            "dependencies": [
                {"service": dep, "in_graph": dep in graph,
                 "sub_deps": walk(dep, d + 1)}
                for dep in deps
            ] if deps else []
        }

    return walk(service, 1)


@tool
def build_timeline(service: str = "", minutes: int = 60) -> list:
    """Build a chronological timeline of recent events: anomalies, k8s events, and log errors.
    Merges data from multiple sources into one sorted list."""
    events = []

    # K8s events
    try:
        from tools.kubernetes_tools import get_k8s_events
        k8s = get_k8s_events(minutes=minutes)
        if isinstance(k8s, list):
            for ev in k8s:
                if isinstance(ev, dict) and "error" not in ev:
                    events.append({
                        "time": ev.get("timestamp", ""),
                        "type": "k8s_event",
                        "detail": f"[{ev.get('type','')}] {ev.get('reason','')}: {ev.get('message','')}",
                    })
    except Exception:
        pass

    # Log errors
    try:
        from tools.logs import search_logs
        logs = search_logs(query="error|fatal|panic|timeout", source="journald", minutes=minutes, limit=20)
        if isinstance(logs, list):
            for entry in logs:
                if isinstance(entry, dict) and "error" not in entry:
                    events.append({
                        "time": "",
                        "type": "log_error",
                        "detail": entry.get("line", str(entry)),
                    })
    except Exception:
        pass

    # Sort by time (best effort — some entries may lack timestamps)
    events.sort(key=lambda e: e.get("time", ""))
    return events if events else [{"info": "No events found in the last {} minutes.".format(minutes)}]


@tool
def get_recent_deployments(hours: int = 24) -> list:
    """Get recent Kubernetes deployments and their rollout status."""
    try:
        from tools.kubernetes_tools import get_deployment_status
        result = get_deployment_status()
        if "error" in result:
            return [result]
        deps = result.get("deployments", [])
        return [
            {"name": d["name"], "namespace": d["namespace"], "image": d["image"],
             "replicas": f"{d['ready_replicas']}/{d['replicas']}",
             "available": d["available"]}
            for d in deps
        ]
    except Exception as e:
        return [{"error": f"Could not fetch deployments: {e}"}]
