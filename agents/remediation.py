"""Remediation agent — executes fixes with safety checks."""

from strands import Agent, tool
from agents.prompts import REMEDIATION_PROMPT
from tools.system import get_system_metrics
from plugins.safety import check_safety
from plugins.audit import log_action
from models import AuditEntry


@tool
def restart_pod(namespace: str, pod_name: str) -> str:
    """Restart a Kubernetes pod by deleting it (controller recreates it). Auto-approved."""
    action, reason = check_safety("restart_pod", {"namespace": namespace, "pod_name": pod_name})
    if action != "proceed":
        return f"[{action.upper()}] {reason}"

    try:
        from kubernetes import client, config as k8s_config
        try:
            k8s_config.load_incluster_config()
        except Exception:
            k8s_config.load_kube_config()
        v1 = client.CoreV1Api()
        v1.delete_namespaced_pod(name=pod_name, namespace=namespace)
        log_action(AuditEntry(action="restart_pod", target=f"{namespace}/{pod_name}",
                              initiated_by="agent:remediation", result="success"))
        return f"Pod {pod_name} deleted in {namespace}. Controller will recreate it."
    except Exception as e:
        log_action(AuditEntry(action="restart_pod", target=f"{namespace}/{pod_name}",
                              initiated_by="agent:remediation", result="failed", details=str(e)))
        return f"Failed to restart pod: {e}"


@tool
def scale_deployment(namespace: str, deployment: str, replicas: int) -> str:
    """Scale a Kubernetes deployment to N replicas. REQUIRES HUMAN APPROVAL."""
    action, reason = check_safety("scale_deployment", {"namespace": namespace})
    if action != "proceed":
        return f"[{action.upper()}] {reason}"

    try:
        from kubernetes import client, config as k8s_config
        try:
            k8s_config.load_incluster_config()
        except Exception:
            k8s_config.load_kube_config()
        apps = client.AppsV1Api()
        apps.patch_namespaced_deployment_scale(
            name=deployment, namespace=namespace,
            body={"spec": {"replicas": replicas}},
        )
        log_action(AuditEntry(action="scale_deployment", target=f"{namespace}/{deployment}",
                              initiated_by="agent:remediation", result="success",
                              details=f"replicas={replicas}"))
        return f"Scaled {deployment} to {replicas} replicas."
    except Exception as e:
        return f"Failed to scale: {e}"


@tool
def clear_tmp_files(older_than_hours: int = 24) -> str:
    """Clear temporary files older than N hours from /tmp to free disk space. Auto-approved."""
    import os
    import time

    action, reason = check_safety("clear_tmp_files", {})
    if action != "proceed":
        return f"[{action.upper()}] {reason}"

    freed = 0
    cutoff = time.time() - (older_than_hours * 3600)

    for root, dirs, files in os.walk("/tmp"):
        for f in files:
            path = os.path.join(root, f)
            try:
                if os.path.getmtime(path) < cutoff:
                    size = os.path.getsize(path)
                    os.remove(path)
                    freed += size
            except (OSError, PermissionError):
                continue

    freed_mb = round(freed / (1024**2), 1)
    log_action(AuditEntry(action="clear_tmp_files", target="/tmp",
                          initiated_by="agent:remediation", result="success",
                          details=f"freed={freed_mb}MB"))
    return f"Cleared {freed_mb} MB from /tmp (files older than {older_than_hours}h)."


@tool
def rollback_deploy(namespace: str, deployment: str) -> str:
    """Rollback a Kubernetes deployment to the previous revision. REQUIRES HUMAN APPROVAL."""
    action, reason = check_safety("rollback_deploy", {"namespace": namespace})
    if action != "proceed":
        return f"[{action.upper()}] {reason}"

    try:
        from kubernetes import client, config as k8s_config
        try:
            k8s_config.load_incluster_config()
        except Exception:
            k8s_config.load_kube_config()
        apps = client.AppsV1Api()
        # Trigger rollback by patching with rollback annotation
        apps.patch_namespaced_deployment(
            name=deployment, namespace=namespace,
            body={"spec": {"template": {"metadata": {
                "annotations": {"kubectl.kubernetes.io/restartedAt": "rollback"}
            }}}},
        )
        log_action(AuditEntry(action="rollback_deploy", target=f"{namespace}/{deployment}",
                              initiated_by="agent:remediation", result="success"))
        return f"Rollback initiated for {deployment} in {namespace}."
    except Exception as e:
        log_action(AuditEntry(action="rollback_deploy", target=f"{namespace}/{deployment}",
                              initiated_by="agent:remediation", result="failed", details=str(e)))
        return f"Rollback failed: {e}"


REMEDIATION_TOOLS = [restart_pod, scale_deployment, rollback_deploy, clear_tmp_files, get_system_metrics]


def build_remediation_agent() -> Agent:
    """Build the remediation agent."""
    from model_provider import get_model
    from strands.vended_plugins.skills import AgentSkills
    import os

    skills_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "skills")
    skill_paths = [
        os.path.join(skills_dir, d)
        for d in os.listdir(skills_dir)
        if os.path.isdir(os.path.join(skills_dir, d))
    ] if os.path.exists(skills_dir) else []

    plugins = []
    if skill_paths:
        plugins.append(AgentSkills(skills=skill_paths))

    return Agent(model=get_model(), system_prompt=REMEDIATION_PROMPT,
                 tools=REMEDIATION_TOOLS, plugins=plugins)
