"""AWS CloudWatch metrics tool."""

import os
from strands import tool


@tool
def get_cloudwatch_metrics(namespace: str, metric_name: str, dimensions: dict,
                           minutes: int = 30, stat: str = "Average") -> dict:
    """Query AWS CloudWatch metrics. Returns datapoints for the specified metric.
    namespace: e.g. 'AWS/ECS', 'AWS/RDS', 'AWS/Lambda', 'AWS/ApplicationELB'
    metric_name: e.g. 'CPUUtilization', 'DatabaseConnections', 'Errors'
    dimensions: e.g. {"ClusterName": "my-cluster"} or {"DBInstanceIdentifier": "mydb"}
    stat: 'Average', 'Sum', 'Maximum', 'Minimum'"""
    try:
        import boto3
        from datetime import datetime, timedelta, timezone

        region = os.environ.get("AWS_REGION", "ap-south-1")
        cw = boto3.client("cloudwatch", region_name=region)

        dim_list = [{"Name": k, "Value": v} for k, v in dimensions.items()]
        end = datetime.now(timezone.utc)
        start = end - timedelta(minutes=minutes)

        resp = cw.get_metric_statistics(
            Namespace=namespace,
            MetricName=metric_name,
            Dimensions=dim_list,
            StartTime=start,
            EndTime=end,
            Period=60,
            Statistics=[stat],
        )

        datapoints = sorted(resp.get("Datapoints", []), key=lambda d: d["Timestamp"])
        return {
            "namespace": namespace,
            "metric": metric_name,
            "stat": stat,
            "datapoints": [
                {"timestamp": dp["Timestamp"].isoformat(), "value": dp.get(stat, 0)}
                for dp in datapoints[-30:]
            ],
            "count": len(datapoints),
        }
    except ImportError:
        return {"error": "boto3 not installed."}
    except Exception as e:
        return {"error": str(e)}


@tool
def list_cloudwatch_alarms(state: str = "ALARM") -> list:
    """List CloudWatch alarms in a given state. state: 'ALARM', 'OK', 'INSUFFICIENT_DATA'."""
    try:
        import boto3
        region = os.environ.get("AWS_REGION", "ap-south-1")
        cw = boto3.client("cloudwatch", region_name=region)
        resp = cw.describe_alarms(StateValue=state, MaxRecords=20)
        return [
            {"name": a["AlarmName"], "metric": a.get("MetricName", ""),
             "namespace": a.get("Namespace", ""), "state": a["StateValue"],
             "reason": a.get("StateReason", "")[:200]}
            for a in resp.get("MetricAlarms", [])
        ]
    except Exception as e:
        return [{"error": str(e)}]
