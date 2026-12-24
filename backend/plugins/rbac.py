"""RBAC — role-based access control for the monitoring agent."""

import os
import logging
from enum import Enum
from config_loader import load_yaml

logger = logging.getLogger("sma.rbac")


class Permission(str, Enum):
    READ_HEALTH = "read:health"
    READ_INCIDENTS = "read:incidents"
    READ_AUDIT = "read:audit_log"
    CHAT_READ = "chat:read_only"
    CHAT_FULL = "chat:full"
    APPROVE = "approve:remediation"
    INVESTIGATE = "investigate"
    CONFIG_WRITE = "config:write"
    MANAGE_AGENTS = "manage:agents"
    MANAGE_USERS = "manage:users"


ROLES = {
    "viewer": [
        Permission.READ_HEALTH, Permission.READ_INCIDENTS,
        Permission.READ_AUDIT, Permission.CHAT_READ,
    ],
    "operator": [
        Permission.READ_HEALTH, Permission.READ_INCIDENTS,
        Permission.READ_AUDIT, Permission.CHAT_FULL,
        Permission.APPROVE, Permission.INVESTIGATE,
    ],
    "admin": list(Permission),
}


def _load_users() -> dict:
    """Load user→role mapping from config/rbac.yaml."""
    data = load_yaml("rbac.yaml")
    return data.get("users", {})


def get_user_role(username: str) -> str:
    users = _load_users()
    return users.get(username, {}).get("role", "viewer")


def check_permission(username: str, permission: Permission) -> bool:
    role = get_user_role(username)
    allowed = ROLES.get(role, [])
    return permission in allowed


def require_permission(username: str, permission: Permission):
    """Raise if user lacks permission."""
    if not check_permission(username, permission):
        raise PermissionError(
            f"User '{username}' (role={get_user_role(username)}) "
            f"lacks permission '{permission.value}'"
        )
