"""Agent health monitor — loop detection, health endpoint, cost tracking."""

import time
import logging
from collections import defaultdict

logger = logging.getLogger("sma.health")


class AgentHealthMonitor:
    """Monitors the agent system itself."""

    def __init__(self):
        self.last_heartbeat: dict[str, float] = {}
        self._tool_calls: dict[str, list[tuple[str, float]]] = {}
        self._token_usage: dict[str, dict] = {}  # incident_id → {input, output, model}

    def record_heartbeat(self, agent_name: str):
        self.last_heartbeat[agent_name] = time.time()

    def record_tool_call(self, agent_name: str, tool_name: str):
        if agent_name not in self._tool_calls:
            self._tool_calls[agent_name] = []
        self._tool_calls[agent_name].append((tool_name, time.time()))

    def is_looping(self, agent_name: str, max_repeats: int = 5, window: int = 60) -> bool:
        """Check if an agent is calling the same tool repeatedly."""
        calls = self._tool_calls.get(agent_name, [])
        now = time.time()
        recent = [c for c in calls if now - c[1] < window]
        if len(recent) < max_repeats:
            return False
        last_n = [c[0] for c in recent[-max_repeats:]]
        return len(set(last_n)) == 1

    def record_tokens(self, incident_id: str, model: str, input_tokens: int, output_tokens: int):
        if incident_id not in self._token_usage:
            self._token_usage[incident_id] = {"input": 0, "output": 0, "model": model}
        self._token_usage[incident_id]["input"] += input_tokens
        self._token_usage[incident_id]["output"] += output_tokens

    def get_cost(self, incident_id: str) -> float:
        """Estimate cost for an incident. Rough pricing per 1K tokens."""
        pricing = {
            "moonshotai.kimi-k2.5": {"input": 0.002, "output": 0.01},
        }
        data = self._token_usage.get(incident_id)
        if not data:
            return 0.0
        p = pricing.get(data["model"], {"input": 0.003, "output": 0.015})
        return (data["input"] / 1000) * p["input"] + (data["output"] / 1000) * p["output"]

    def get_total_cost(self) -> float:
        return sum(self.get_cost(iid) for iid in self._token_usage)

    def get_health(self) -> dict:
        now = time.time()
        agents = {}
        for name, ts in self.last_heartbeat.items():
            age = now - ts
            agents[name] = {
                "healthy": age < 120,
                "last_seen_seconds_ago": round(age),
                "looping": self.is_looping(name),
            }
        return {
            "agents": agents,
            "total_incidents_tracked": len(self._token_usage),
            "total_cost_estimate": round(self.get_total_cost(), 4),
        }


# Singleton
health_monitor = AgentHealthMonitor()
