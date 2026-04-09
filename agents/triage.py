"""Triage agent — classifies and routes events."""

from strands import Agent, tool
from agents.prompts import TRIAGE_PROMPT, DIAGNOSTICS_PROMPT
from tools import ALL_TOOLS
from model_provider import get_model


def build_diagnostics_agent() -> Agent:
    return Agent(model=get_model(), system_prompt=DIAGNOSTICS_PROMPT, tools=ALL_TOOLS)


_diagnostics = None


def _get_diagnostics():
    global _diagnostics
    if _diagnostics is None:
        _diagnostics = build_diagnostics_agent()
    return _diagnostics


@tool
def investigate(event_description: str) -> str:
    """Perform deep-dive root cause analysis on an infrastructure event.
    Pass the event summary and any known context."""
    agent = _get_diagnostics()
    result = agent(f"Investigate this infrastructure event:\n{event_description}")
    return str(result)


def build_triage_agent() -> Agent:
    """Build the triage agent that classifies events and delegates to diagnostics."""
    return Agent(
        model=get_model(),
        system_prompt=TRIAGE_PROMPT,
        tools=ALL_TOOLS + [investigate],
    )
