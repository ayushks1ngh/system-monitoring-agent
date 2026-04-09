"""Configuration loader."""

import os
import yaml

CONFIG_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config")


def load_yaml(filename: str) -> dict:
    path = os.path.join(CONFIG_DIR, filename)
    if not os.path.exists(path):
        return {}
    with open(path) as f:
        return yaml.safe_load(f) or {}


def load_thresholds() -> dict:
    data = load_yaml("thresholds.yaml")
    flat = {}
    for metric, levels in data.get("thresholds", {}).items():
        for level, value in levels.items():
            flat[f"{metric}.{level}"] = value
    return flat


def load_approved_actions() -> dict:
    return load_yaml("approved_actions.yaml").get("actions", {})


def load_collectors_config() -> dict:
    return load_yaml("collectors.yaml").get("collectors", {})


def load_services_graph() -> dict:
    return load_yaml("services.yaml").get("services", {}) or {}


def load_model_config() -> dict:
    data = load_yaml("model.yaml")
    return data.get("model", {})


def validate_config():
    """Validate all config files on startup. Returns list of errors."""
    errors = []
    t = load_yaml("thresholds.yaml")
    if not t.get("thresholds"):
        errors.append("thresholds.yaml: missing 'thresholds' key")
    a = load_yaml("approved_actions.yaml")
    if not a.get("actions"):
        errors.append("approved_actions.yaml: missing 'actions' key")
    m = load_yaml("model.yaml")
    if not m.get("model", {}).get("provider"):
        errors.append("model.yaml: missing 'model.provider'")
    return errors
