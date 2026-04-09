"""Multi-tenancy — team-scoped access to services and namespaces."""

import logging
from config_loader import load_yaml

logger = logging.getLogger("sma.tenancy")


def _load_teams() -> dict:
    data = load_yaml("teams.yaml")
    return data.get("teams", {})


def get_user_team(username: str) -> str | None:
    teams = _load_teams()
    for team_name, team_cfg in teams.items():
        if username in team_cfg.get("members", []):
            return team_name
    return None


def get_team_scope(team_name: str) -> dict:
    """Get the namespaces and services a team can see."""
    teams = _load_teams()
    team = teams.get(team_name, {})
    return {
        "namespaces": team.get("namespaces", []),
        "services": team.get("services", []),
    }


def filter_for_user(username: str, items: list[dict],
                    namespace_key: str = "namespace",
                    service_key: str = "service") -> list[dict]:
    """Filter a list of items to only those the user's team can see."""
    team = get_user_team(username)
    if not team:
        return []

    scope = get_team_scope(team)
    namespaces = scope["namespaces"]
    services = scope["services"]

    # Wildcard = see everything
    if "*" in namespaces and "*" in services:
        return items

    result = []
    for item in items:
        ns_match = "*" in namespaces or item.get(namespace_key, "") in namespaces
        svc_match = "*" in services or item.get(service_key, "") in services
        if ns_match or svc_match:
            result.append(item)
    return result
