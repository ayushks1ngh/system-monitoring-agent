"""Triage agent — classifies and routes events."""

from strands import Agent, tool
from agents.prompts import TRIAGE_PROMPT, DIAGNOSTICS_PROMPT
from agents.remediation import build_remediation_agent
from tools import ALL_TOOLS
from model_provider import get_model


def build_diagnostics_agent() -> Agent:
    return Agent(model=get_model(), system_prompt=DIAGNOSTICS_PROMPT, tools=ALL_TOOLS, callback_handler=None)


@tool
def investigate(event_description: str) -> str:
    """Perform deep-dive root cause analysis on an infrastructure event.
    Pass the event summary and any known context."""
    # A new agent each time: agents are single-threaded and must not mix incidents.
    return str(build_diagnostics_agent()(f"Investigate this infrastructure event:\n{event_description}"))


@tool
def remediate(root_cause: str) -> str:
    """Hand a diagnosed problem to the remediation agent, which follows runbooks.
    Include the namespace, pod or deployment, and the evidence. Risky fixes wait for human approval."""
    return str(build_remediation_agent()(f"Fix this diagnosed problem:\n{root_cause}"))


def build_triage_agent() -> Agent:
    """Triage classifies an incident, then delegates to diagnostics and remediation."""
    return Agent(model=get_model(), system_prompt=TRIAGE_PROMPT, callback_handler=None,
                 tools=ALL_TOOLS + [investigate, remediate])
