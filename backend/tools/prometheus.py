"""Prometheus/Grafana query tool."""

import os
import requests
from strands import tool

PROMETHEUS_URL = os.environ.get("PROMETHEUS_URL", "http://localhost:9090")


@tool
def query_prometheus(promql: str, duration: str = "30m") -> dict:
    """Execute a PromQL query against Prometheus. Returns metric results.
    Example: query_prometheus('rate(http_requests_total[5m])', '1h')"""
    try:
        resp = requests.get(
            f"{PROMETHEUS_URL}/api/v1/query",
            params={"query": promql, "time": "", "timeout": "10s"},
            timeout=10,
        )
        resp.raise_for_status()
        data = resp.json()
        if data.get("status") != "success":
            return {"error": data.get("error", "Query failed")}
        results = data.get("data", {}).get("result", [])
        return {
            "query": promql,
            "result_count": len(results),
            "results": [
                {"metric": r.get("metric", {}), "value": r.get("value", [])}
                for r in results[:20]
            ],
        }
    except requests.ConnectionError:
        return {"error": f"Prometheus not reachable at {PROMETHEUS_URL}"}
    except requests.RequestException as e:
        return {"error": str(e)}


@tool
def query_prometheus_range(promql: str, duration: str = "1h", step: str = "60s") -> dict:
    """Execute a PromQL range query. Returns time-series data.
    Example: query_prometheus_range('node_cpu_seconds_total', '1h', '60s')"""
    try:
        import time
        end = time.time()
        dur_seconds = _parse_duration(duration)
        start = end - dur_seconds

        resp = requests.get(
            f"{PROMETHEUS_URL}/api/v1/query_range",
            params={"query": promql, "start": start, "end": end, "step": step},
            timeout=10,
        )
        resp.raise_for_status()
        data = resp.json()
        if data.get("status") != "success":
            return {"error": data.get("error", "Query failed")}
        results = data.get("data", {}).get("result", [])
        return {
            "query": promql,
            "duration": duration,
            "series_count": len(results),
            "results": [
                {"metric": r.get("metric", {}), "values_count": len(r.get("values", []))}
                for r in results[:10]
            ],
        }
    except requests.ConnectionError:
        return {"error": f"Prometheus not reachable at {PROMETHEUS_URL}"}
    except requests.RequestException as e:
        return {"error": str(e)}


def _parse_duration(d: str) -> int:
    """Parse '30m', '1h', '2d' to seconds."""
    units = {"s": 1, "m": 60, "h": 3600, "d": 86400}
    if d[-1] in units:
        return int(d[:-1]) * units[d[-1]]
    return int(d)
