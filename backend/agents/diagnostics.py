"""Diagnostics agent — root cause analysis."""

from strands import Agent
from agents.prompts import DIAGNOSTICS_PROMPT
from tools import ALL_TOOLS
from model_provider import get_model


def build_diagnostics_agent() -> Agent:
    """Build the diagnostics agent for root cause analysis."""
    return Agent(model=get_model(), system_prompt=DIAGNOSTICS_PROMPT, tools=ALL_TOOLS, callback_handler=None)
