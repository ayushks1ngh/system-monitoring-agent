"""System metrics collection tools using psutil."""

import os
import socket
import psutil
from strands import tool


@tool
def get_system_metrics() -> dict:
    """Get current system metrics: CPU, memory, disk, network, and load average for this node."""
    cpu = psutil.cpu_percent(interval=1, percpu=False)
    mem = psutil.virtual_memory()
    disk = psutil.disk_usage("/")
    net = psutil.net_io_counters()
    load = os.getloadavg()

    return {
        "node": socket.gethostname(),
        "cpu_percent": cpu,
        "memory": {
            "percent": mem.percent,
            "used_gb": round(mem.used / (1024**3), 2),
            "total_gb": round(mem.total / (1024**3), 2),
            "available_gb": round(mem.available / (1024**3), 2),
        },
        "disk": {
            "percent": disk.percent,
            "used_gb": round(disk.used / (1024**3), 2),
            "total_gb": round(disk.total / (1024**3), 2),
            "free_gb": round(disk.free / (1024**3), 2),
        },
        "network": {
            "bytes_sent_mb": round(net.bytes_sent / (1024**2), 2),
            "bytes_recv_mb": round(net.bytes_recv / (1024**2), 2),
        },
        "load_avg": dict(zip(("1m", "5m", "15m"), (round(v, 2) for v in load))),
    }


@tool
def get_disk_usage_all() -> list:
    """Get disk usage for all mounted partitions."""
    result = []
    for part in psutil.disk_partitions(all=False):
        try:
            usage = psutil.disk_usage(part.mountpoint)
            result.append({
                "mountpoint": part.mountpoint,
                "device": part.device,
                "fstype": part.fstype,
                "percent": usage.percent,
                "used_gb": round(usage.used / (1024**3), 2),
                "total_gb": round(usage.total / (1024**3), 2),
            })
        except PermissionError:
            continue
    return result


@tool
def get_top_processes(n: int = 10) -> list:
    """Get top N processes by CPU usage."""
    procs = []
    for p in psutil.process_iter(["pid", "name", "cpu_percent", "memory_percent"]):
        try:
            procs.append(p.info)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    procs.sort(key=lambda x: x.get("cpu_percent", 0) or 0, reverse=True)
    return procs[:n]
