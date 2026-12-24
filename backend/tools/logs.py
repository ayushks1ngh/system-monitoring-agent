"""Log search tools."""

import subprocess
import os
import re
from strands import tool


@tool
def search_logs(query: str, source: str = "journald", minutes: int = 30, limit: int = 50) -> list:
    """Search system and application logs for a pattern.
    source: 'journald' (systemd), 'file' (grep log files), 'k8s' (pod logs).
    Returns matching log lines."""

    if source == "journald":
        return _search_journald(query, minutes, limit)
    elif source == "file":
        return _search_files(query, minutes, limit)
    elif source == "k8s":
        return _search_k8s_logs(query, minutes, limit)
    else:
        return [{"error": f"Unknown source: {source}. Use journald, file, or k8s."}]


def _search_journald(query: str, minutes: int, limit: int) -> list:
    try:
        result = subprocess.run(
            ["journalctl", f"--since={minutes} min ago", "--no-pager", "-o", "short-iso"],
            capture_output=True, text=True, timeout=10,
        )
        lines = result.stdout.strip().split("\n")
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return [{"error": "journalctl not available or timed out."}]

    pattern = re.compile(re.escape(query), re.IGNORECASE)
    matches = [line for line in lines if pattern.search(line)]
    return [{"line": m} for m in matches[-limit:]]


def _search_files(query: str, minutes: int, limit: int) -> list:
    log_paths = ["/var/log/syslog", "/var/log/auth.log", "/var/log/kern.log"]
    matches = []
    pattern = re.compile(re.escape(query), re.IGNORECASE)

    for path in log_paths:
        if not os.path.exists(path):
            continue
        try:
            with open(path, errors="replace") as f:
                # Read last 10000 lines to stay fast
                lines = f.readlines()[-10000:]
                for line in lines:
                    if pattern.search(line):
                        matches.append({"file": path, "line": line.strip()})
        except PermissionError:
            matches.append({"file": path, "error": "Permission denied"})

    return matches[-limit:]


def _search_k8s_logs(query: str, minutes: int, limit: int) -> list:
    try:
        from kubernetes import client, config as k8s_config
        try:
            k8s_config.load_incluster_config()
        except k8s_config.ConfigException:
            k8s_config.load_kube_config()
        v1 = client.CoreV1Api()
    except Exception:
        return [{"error": "Kubernetes not available."}]

    matches = []
    pattern = re.compile(re.escape(query), re.IGNORECASE)

    try:
        pods = v1.list_pod_for_all_namespaces(limit=50).items
        for pod in pods:
            try:
                logs = v1.read_namespaced_pod_log(
                    name=pod.metadata.name,
                    namespace=pod.metadata.namespace,
                    tail_lines=200,
                    since_seconds=minutes * 60,
                )
                for line in logs.split("\n"):
                    if pattern.search(line):
                        matches.append({
                            "pod": pod.metadata.name,
                            "namespace": pod.metadata.namespace,
                            "line": line.strip(),
                        })
            except Exception:
                continue
    except Exception as e:
        return [{"error": str(e)}]

    return matches[-limit:]
