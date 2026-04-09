"""APM trace tools — AWS X-Ray."""

import os
from strands import tool


@tool
def get_xray_traces(service: str = "", minutes: int = 30, limit: int = 10) -> dict:
    """Fetch recent AWS X-Ray traces. Optionally filter by service name."""
    try:
        import boto3
        from datetime import datetime, timedelta, timezone

        region = os.environ.get("AWS_REGION", "ap-south-1")
        xray = boto3.client("xray", region_name=region)

        end = datetime.now(timezone.utc)
        start = end - timedelta(minutes=minutes)

        filter_expr = f'service("{service}")' if service else ""
        resp = xray.get_trace_summaries(
            StartTime=start, EndTime=end,
            FilterExpression=filter_expr if filter_expr else None,
            Sampling=True,
        )

        summaries = resp.get("TraceSummaries", [])[:limit]
        return {
            "service": service or "(all)",
            "trace_count": len(summaries),
            "traces": [
                {"id": t["Id"], "duration": t.get("Duration", 0),
                 "status": t.get("Http", {}).get("HttpStatus", ""),
                 "has_error": t.get("HasError", False),
                 "has_fault": t.get("HasFault", False),
                 "response_time_ms": round(t.get("ResponseTime", 0) * 1000, 1)}
                for t in summaries
            ],
        }
    except ImportError:
        return {"error": "boto3 not installed."}
    except Exception as e:
        return {"error": str(e)}


@tool
def get_xray_service_map(minutes: int = 30) -> dict:
    """Get AWS X-Ray service map showing service dependencies and health."""
    try:
        import boto3
        from datetime import datetime, timedelta, timezone

        region = os.environ.get("AWS_REGION", "ap-south-1")
        xray = boto3.client("xray", region_name=region)

        end = datetime.now(timezone.utc)
        start = end - timedelta(minutes=minutes)

        resp = xray.get_service_graph(StartTime=start, EndTime=end)
        services = resp.get("Services", [])
        return {
            "service_count": len(services),
            "services": [
                {"name": s.get("Name", ""), "type": s.get("Type", ""),
                 "edges": len(s.get("Edges", [])),
                 "ok_count": s.get("SummaryStatistics", {}).get("OkCount", 0),
                 "error_count": s.get("SummaryStatistics", {}).get("ErrorStatistics", {}).get("TotalCount", 0),
                 "fault_count": s.get("SummaryStatistics", {}).get("FaultStatistics", {}).get("TotalCount", 0)}
                for s in services
            ],
        }
    except Exception as e:
        return {"error": str(e)}
