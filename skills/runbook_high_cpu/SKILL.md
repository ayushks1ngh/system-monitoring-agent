# Runbook: High CPU Usage

## When to use
CPU usage exceeds 75% (warning) or 90% (critical) on a node or pod.

## Investigation Steps
1. Check system metrics: `get_system_metrics()`
2. Get top processes: `get_top_processes(n=10)`
3. Check recent deployments or config changes
4. Search logs for errors: `search_logs(query="error|timeout|slow")`

## Decision Tree
- If single process consuming CPU → identify process, check if expected
- If post-deployment spike → recommend rollback
- If gradual increase → capacity issue, recommend scaling
- If system process (kswapd, oom-killer) → memory pressure causing CPU thrash

## Remediation
- Runaway process: restart the pod/container
- Post-deploy: `rollback_deploy`
- Capacity: `scale_deployment` to add replicas
- Temporary: monitor for 10 minutes, may self-resolve
