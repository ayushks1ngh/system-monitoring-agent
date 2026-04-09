"""Kubernetes monitoring tools."""

from strands import tool


def _get_clients():
    try:
        from kubernetes import client, config as k8s_config
        try:
            k8s_config.load_incluster_config()
        except k8s_config.ConfigException:
            k8s_config.load_kube_config()
        return client.CoreV1Api(), client.AppsV1Api()
    except Exception:
        return None, None


@tool
def get_pod_status(namespace: str = "default", name: str = "") -> dict:
    """Get Kubernetes pod status, conditions, restart count, and resource usage.
    If name is empty, returns all pods in the namespace."""
    v1, _ = _get_clients()
    if not v1:
        return {"error": "Kubernetes not available. Not running in a cluster or kubeconfig not found."}

    try:
        if name:
            pods = [v1.read_namespaced_pod(name=name, namespace=namespace)]
        else:
            pods = v1.list_namespaced_pod(namespace=namespace).items
    except Exception as e:
        return {"error": str(e)}

    results = []
    for pod in pods:
        info = {
            "name": pod.metadata.name,
            "namespace": pod.metadata.namespace,
            "phase": pod.status.phase,
            "node": pod.spec.node_name,
        }

        # Restart count
        if pod.status.container_statuses:
            info["restart_count"] = sum(
                cs.restart_count for cs in pod.status.container_statuses
            )
            info["ready"] = all(cs.ready for cs in pod.status.container_statuses)
        else:
            info["restart_count"] = 0
            info["ready"] = False

        # Conditions
        if pod.status.conditions:
            info["conditions"] = [
                {"type": c.type, "status": c.status, "reason": c.reason or ""}
                for c in pod.status.conditions
            ]

        results.append(info)

    return {"pods": results, "total": len(results)}


@tool
def get_k8s_events(namespace: str = "default", minutes: int = 30) -> list:
    """Get recent Kubernetes events (warnings, errors, scaling) in a namespace."""
    v1, _ = _get_clients()
    if not v1:
        return [{"error": "Kubernetes not available."}]

    import datetime
    cutoff = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(minutes=minutes)

    try:
        events = v1.list_namespaced_event(namespace=namespace).items
    except Exception as e:
        return [{"error": str(e)}]

    results = []
    for ev in events:
        ts = ev.last_timestamp or ev.event_time
        if ts and ts.replace(tzinfo=datetime.timezone.utc) < cutoff:
            continue
        results.append({
            "type": ev.type,
            "reason": ev.reason,
            "message": ev.message,
            "object": f"{ev.involved_object.kind}/{ev.involved_object.name}",
            "count": ev.count,
            "timestamp": str(ts),
        })

    # Warnings first, then by time
    results.sort(key=lambda x: (x["type"] != "Warning", x["timestamp"]), reverse=True)
    return results


@tool
def get_deployment_status(namespace: str = "default", name: str = "") -> dict:
    """Get Kubernetes deployment rollout status and replica counts."""
    _, apps = _get_clients()
    if not apps:
        return {"error": "Kubernetes not available."}

    try:
        if name:
            deps = [apps.read_namespaced_deployment(name=name, namespace=namespace)]
        else:
            deps = apps.list_namespaced_deployment(namespace=namespace).items
    except Exception as e:
        return {"error": str(e)}

    results = []
    for d in deps:
        results.append({
            "name": d.metadata.name,
            "namespace": d.metadata.namespace,
            "replicas": d.spec.replicas,
            "ready_replicas": d.status.ready_replicas or 0,
            "updated_replicas": d.status.updated_replicas or 0,
            "available": (d.status.ready_replicas or 0) == d.spec.replicas,
            "image": d.spec.template.spec.containers[0].image if d.spec.template.spec.containers else "",
        })

    return {"deployments": results, "total": len(results)}
