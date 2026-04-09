"""Model provider — configurable via env vars or config/model.yaml."""

import os
from config_loader import load_model_config

_cached_model = None

TRACE_ATTRIBUTES = {
    "service.name": "system-monitoring-agent",
    "agent.framework": "strands",
}


def get_model():
    global _cached_model
    if _cached_model is not None:
        return _cached_model

    cfg = load_model_config()
    provider = os.environ.get("MODEL_PROVIDER", cfg.get("provider", "bedrock"))
    model_id = os.environ.get("MODEL_ID", cfg.get("model_id", "moonshotai.kimi-k2.5"))
    region = os.environ.get("AWS_REGION", cfg.get("region", "ap-south-1"))

    if provider == "bedrock":
        from strands.models.bedrock import BedrockModel
        _cached_model = BedrockModel(model_id=model_id, region_name=region)
    elif provider == "openai":
        from strands.models.openai import OpenAIModel
        _cached_model = OpenAIModel(model_id=model_id) if model_id else OpenAIModel()
    elif provider == "anthropic":
        from strands.models.anthropic import AnthropicModel
        _cached_model = AnthropicModel(model_id=model_id) if model_id else AnthropicModel()
    else:
        raise ValueError(f"Unknown provider: {provider}")

    return _cached_model


def get_trace_attributes(**extra) -> dict:
    attrs = TRACE_ATTRIBUTES.copy()
    attrs.update(extra)
    return attrs
