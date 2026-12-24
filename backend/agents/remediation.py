"""Remediation agent — executes fixes with safety checks."""

from strands import Agent, tool
from agents.prompts import REMEDIATION_PROMPT
from tools.kubernetes_tools import get_deployment_status, get_k8s_events, get_pod_status
from tools.logs import search_logs
from tools.system import get_system_metrics
from plugins.approvals import request_approval
from plugins.audit import log_action
from plugins.cleanup import clear_old_tmp_files
from plugins.safety import check_rate_limit, check_safety
from models import AuditEntry


def _load_kube():
    from kubernetes import client, config as k8s_config
    try:
        k8s_config.load_incluster_config()
    except Exception:
        k8s_config.load_kube_config()
    return client


def _run_approved(action: str, target: str, details: str, fn) -> str:
    """Run an approved action. Raises on failure; approvals.resolve() audits and reports that."""
    if not check_rate_limit(action, target):
        raise RuntimeError(f"rate limited: too many '{action}' calls on {target} recently")
    message = fn()
    log_action(AuditEntry(action=action, target=target, initiated_by="agent:remediation",
                          result="success", details=message))
    return message


def _run(action: str, target: str, details: str, fn) -> str:
    try:
        message = fn()
    except Exception as e:
        log_action(AuditEntry(action=action, target=target, initiated_by="agent:remediation",
                              result="failed", details=f"{details}: {e}"))
        return f"{action} on {target} failed: {e}"
    log_action(AuditEntry(action=action, target=target, initiated_by="agent:remediation",
                          result="success", details=message))
    return message


def _gate(action: str, target: str, details: str, tool_input: dict, fn) -> str:
    """Run now, queue for approval, or refuse, according to check_safety."""
    verdict, reason = check_safety(action, tool_input)
    if verdict == "proceed":  # check_safety has already counted this against the rate limit
        return _run(action, target, details, fn)
    if verdict == "approve":
        aid = request_approval(action, target, details,
                               lambda: _run_approved(action, target, details, fn))
        return (f"[APPROVAL REQUIRED] {action} on {target} ({details}) has NOT run. "
                f"Approval id: {aid}. A human must approve it in the dashboard, Slack, "
                f"or the CLI with: /approve {aid}")
    return f"[{verdict.upper()}] {reason or 'Not permitted.'}"


@tool
def restart_pod(namespace: str, pod_name: str) -> str:
    """Restart a Kubernetes pod by deleting it (its controller recreates it)."""
    def run():
        _load_kube().CoreV1Api().delete_namespaced_pod(name=pod_name, namespace=namespace)
        return f"Pod {pod_name} deleted in {namespace}. Its controller will recreate it."

    return _gate("restart_pod", f"{namespace}/{pod_name}", "delete pod",
                 {"namespace": namespace, "pod_name": pod_name}, run)


@tool
def scale_deployment(namespace: str, deployment: str, replicas: int) -> str:
    """Request scaling a Kubernetes deployment to N replicas. Runs only after human approval."""
    if replicas < 0:
        return "[BLOCK] replicas must be 0 or more."

    def run():
        _load_kube().AppsV1Api().patch_namespaced_deployment_scale(
            name=deployment, namespace=namespace, body={"spec": {"replicas": replicas}})
        return f"Scaled {deployment} to {replicas} replicas."

    return _gate("scale_deployment", f"{namespace}/{deployment}", f"replicas={replicas}",
                 {"namespace": namespace, "deployment": deployment}, run)


@tool
def clear_tmp_files(older_than_hours: int = 24) -> str:
    """Delete temp files untouched for N hours (minimum 1) to free disk space."""
    return _gate("clear_tmp_files", "tmp", f"older than {older_than_hours}h", {},
                 lambda: f"Cleared {clear_old_tmp_files(older_than_hours)} MB of old temp files.")


REVISION = "deployment.kubernetes.io/revision"


def _rollback(client, namespace: str, deployment: str) -> str:
    """Restore the pod template of the previous ReplicaSet revision (like `kubectl rollout undo`)."""
    apps = client.AppsV1Api()
    dep = apps.read_namespaced_deployment(name=deployment, namespace=namespace)
    current = int((dep.metadata.annotations or {}).get(REVISION, 0))
    older = []
    for rs in apps.list_namespaced_replica_set(namespace=namespace).items:
        owned = any(o.uid == dep.metadata.uid for o in rs.metadata.owner_references or [])
        revision = int((rs.metadata.annotations or {}).get(REVISION, 0))
        if owned and 0 < revision < current:
            older.append((revision, rs))
    if not older:
        raise RuntimeError(f"no earlier revision of {namespace}/{deployment} to roll back to")

    revision, previous = max(older, key=lambda x: x[0])
    template = previous.spec.template
    (template.metadata.labels or {}).pop("pod-template-hash", None)
    dep.spec.template = template
    # Replace (not patch) so containers added since are removed; resourceVersion guards races.
    apps.replace_namespaced_deployment(name=deployment, namespace=namespace, body=dep)
    return f"Rolled back {deployment} from revision {current} to the template of revision {revision}."


@tool
def rollback_deploy(namespace: str, deployment: str) -> str:
    """Request rolling back a deployment to its previous revision. Runs only after human approval."""
    return _gate("rollback_deploy", f"{namespace}/{deployment}", "to previous revision",
                 {"namespace": namespace, "deployment": deployment},
                 lambda: _rollback(_load_kube(), namespace, deployment))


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

    # Read tools let it verify a fix and follow the runbooks
    tools = REMEDIATION_TOOLS + [get_pod_status, get_deployment_status, get_k8s_events, search_logs]
    return Agent(model=get_model(), system_prompt=REMEDIATION_PROMPT,
                 tools=tools, plugins=plugins, callback_handler=None)
