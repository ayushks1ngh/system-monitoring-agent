"""Docker monitoring tools."""

import docker
from strands import tool


def _get_client():
    try:
        return docker.from_env()
    except docker.errors.DockerException:
        return None


@tool
def get_docker_status(container_name: str = "") -> dict:
    """Get Docker container status, health, resource usage, and restart count.
    If container_name is empty, returns status of all running containers."""
    client = _get_client()
    if not client:
        return {"error": "Docker not available or not running."}

    try:
        if container_name:
            containers = [client.containers.get(container_name)]
        else:
            containers = client.containers.list(all=True)
    except docker.errors.NotFound:
        return {"error": f"Container '{container_name}' not found."}

    results = []
    for c in containers:
        info = {
            "name": c.name,
            "id": c.short_id,
            "status": c.status,
            "image": str(c.image.tags[0]) if c.image.tags else str(c.image.id[:12]),
            "restart_count": c.attrs.get("RestartCount", 0),
        }

        # Health check
        health = c.attrs.get("State", {}).get("Health")
        if health:
            info["health"] = health.get("Status", "unknown")

        # Resource stats (only for running containers)
        if c.status == "running":
            try:
                stats = c.stats(stream=False)
                # CPU
                cpu_delta = stats["cpu_stats"]["cpu_usage"]["total_usage"] - \
                            stats["precpu_stats"]["cpu_usage"]["total_usage"]
                system_delta = stats["cpu_stats"]["system_cpu_usage"] - \
                               stats["precpu_stats"]["system_cpu_usage"]
                num_cpus = stats["cpu_stats"].get("online_cpus", 1)
                cpu_pct = (cpu_delta / system_delta) * num_cpus * 100 if system_delta > 0 else 0

                # Memory
                mem_usage = stats["memory_stats"].get("usage", 0)
                mem_limit = stats["memory_stats"].get("limit", 1)

                info["cpu_percent"] = round(cpu_pct, 2)
                info["memory_mb"] = round(mem_usage / (1024**2), 1)
                info["memory_limit_mb"] = round(mem_limit / (1024**2), 1)
                info["memory_percent"] = round((mem_usage / mem_limit) * 100, 1)
            except (KeyError, ZeroDivisionError):
                pass

        results.append(info)

    return {"containers": results, "total": len(results)}


@tool
def get_docker_logs(container_name: str, tail: int = 50) -> str:
    """Get recent logs from a Docker container."""
    client = _get_client()
    if not client:
        return "Docker not available."
    try:
        container = client.containers.get(container_name)
        logs = container.logs(tail=tail, timestamps=True).decode("utf-8", errors="replace")
        return logs
    except docker.errors.NotFound:
        return f"Container '{container_name}' not found."
