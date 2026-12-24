"""Safety steering handler — blocks destructive commands, requires approval for risky ones."""

import re
import time
import logging

from config_loader import load_approved_actions

logger = logging.getLogger("sma.safety")

BLOCKED_PATTERNS = [
    r"kubectl\s+delete\s+(namespace|node|clusterrole)",
    r"DROP\s+(DATABASE|TABLE|SCHEMA)",
    r"rm\s+-rf\s+/(?!tmp|var/tmp)",
    r"shutdown|reboot|halt|poweroff",
    r"chmod\s+777",
    r"curl.*\|\s*(bash|sh)",
]

# Always enforced, whatever config/approved_actions.yaml says
BLOCKED_TOOLS = {
    "delete_namespace", "delete_persistent_volume",
    "modify_network_policy", "exec_arbitrary_command",
}

APPROVAL_REQUIRED_TOOLS = {
    "scale_deployment", "rollback_deploy", "modify_resource_limits", "drain_node",
}

# Actions that change something. They need approval unless listed under auto_approved.
REMEDIATION_TOOLS = APPROVAL_REQUIRED_TOOLS | {"restart_pod", "clear_tmp_files", "flush_cache"}

_auto_approved_override: list | None = None


def set_auto_approved(actions: list | None):
    """Apply a list pushed by the global plane (None = use the config file)."""
    global _auto_approved_override
    _auto_approved_override = actions

# Rate limits: {tool_name: (max_calls, window_seconds)}
RATE_LIMITS = {
    "restart_pod": (3, 600),
    "scale_deployment": (2, 1800),
    "rollback_deploy": (1, 3600),
    "clear_tmp_files": (1, 3600),
    "flush_cache": (2, 600),
}

_rate_history: dict[str, list[float]] = {}


def check_rate_limit(tool_name: str, target: str = "") -> bool:
    """Returns True if allowed, False if rate-limited."""
    limit = RATE_LIMITS.get(tool_name)
    if not limit:
        return True

    max_calls, window = limit
    key = f"{tool_name}:{target}"
    now = time.time()

    history = _rate_history.get(key, [])
    history = [t for t in history if now - t < window]

    if len(history) >= max_calls:
        return False

    history.append(now)
    _rate_history[key] = history
    return True


def check_safety(tool_name: str, tool_input: dict) -> tuple[str, str]:
    """Check if a tool call is safe.

    Returns:
        (action, reason) where action is 'proceed', 'block', 'approve', or 'rate_limited'
    """
    # Hard block by tool name
    config = load_approved_actions()
    if tool_name in BLOCKED_TOOLS or tool_name in config.get("blocked", []):
        reason = f"Tool '{tool_name}' is permanently blocked."
        logger.warning(f"BLOCKED: {reason}")
        return "block", reason

    # Hard block by input pattern
    input_str = str(tool_input)
    for pattern in BLOCKED_PATTERNS:
        if re.search(pattern, input_str, re.IGNORECASE):
            reason = f"Input matches destructive pattern."
            logger.warning(f"BLOCKED: {reason} (tool={tool_name})")
            return "block", reason

    # Approval required
    auto = config.get("auto_approved", []) if _auto_approved_override is None else _auto_approved_override
    if tool_name in APPROVAL_REQUIRED_TOOLS or tool_name in config.get("approval_required", []) or \
            (tool_name in REMEDIATION_TOOLS and tool_name not in auto):
        reason = f"⚠️ '{tool_name}' requires human approval."
        return "approve", reason

    # Rate limit
    target = str(tool_input.get("namespace", "") or tool_input.get("container_name", ""))
    if not check_rate_limit(tool_name, target):
        reason = f"Rate limited: too many '{tool_name}' calls recently."
        logger.warning(f"RATE LIMITED: {reason}")
        return "rate_limited", reason

    return "proceed", ""
