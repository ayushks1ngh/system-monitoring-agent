# Runbook: Kubernetes Pod Crash Loop

## When to use
Pod is in CrashLoopBackOff state with repeated restarts.

## Investigation Steps
1. Check pod events: `get_k8s_events(namespace, pod_name)`
2. Check pod logs: `search_logs(query="error|fatal|OOMKilled", source="k8s")`
3. Check resource limits: `get_pod_status(namespace, pod_name)`

## Decision Tree
- If OOMKilled → increase memory limit (approval required)
- If application error → check recent deployments, recommend rollback
- If dependency failure → check upstream services
- If image pull error → check image tag and registry access

## Remediation
- OOM: `scale_deployment` or increase limits
- Bad deploy: `rollback_deploy`
- Transient: `restart_pod`
