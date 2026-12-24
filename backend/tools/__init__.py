"""Init for tools package — exports all tools for easy import."""

from tools.system import get_system_metrics, get_disk_usage_all, get_top_processes
from tools.docker_tools import get_docker_status, get_docker_logs
from tools.kubernetes_tools import get_pod_status, get_k8s_events, get_deployment_status
from tools.logs import search_logs
from tools.notifications import notify_slack, send_alert_to_slack, send_webhook
from tools.investigation import walk_dependency_graph, build_timeline, get_recent_deployments
from tools.prometheus import query_prometheus, query_prometheus_range
from tools.cloudwatch import get_cloudwatch_metrics, list_cloudwatch_alarms
from tools.cicd import get_pipeline_status, get_failed_pipeline_logs
from tools.pagerduty import create_pagerduty_incident, resolve_pagerduty_incident
from tools.apm import get_xray_traces, get_xray_service_map
from tools.incident_store import search_past_incidents, get_incident_stats
from tools.accuracy import get_investigation_accuracy, submit_accuracy_feedback

ALL_TOOLS = [
    get_system_metrics,
    get_disk_usage_all,
    get_top_processes,
    get_docker_status,
    get_docker_logs,
    get_pod_status,
    get_k8s_events,
    get_deployment_status,
    search_logs,
    notify_slack,
    send_alert_to_slack,
    send_webhook,
    walk_dependency_graph,
    build_timeline,
    get_recent_deployments,
    query_prometheus,
    query_prometheus_range,
    get_cloudwatch_metrics,
    list_cloudwatch_alarms,
    get_pipeline_status,
    get_failed_pipeline_logs,
    create_pagerduty_incident,
    resolve_pagerduty_incident,
    get_xray_traces,
    get_xray_service_map,
    search_past_incidents,
    get_incident_stats,
    get_investigation_accuracy,
    submit_accuracy_feedback,
]
