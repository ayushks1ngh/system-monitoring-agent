"""Configuration loader."""

import os
import yaml

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_DIR = os.path.join(BASE_DIR, "config")


def data_path(filename: str) -> str:
    """Path for a runtime state file. Set SMA_DATA_DIR to keep state on a volume."""
    folder = os.environ.get("SMA_DATA_DIR") or BASE_DIR
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, filename)


def flatten_thresholds(data: dict) -> dict:
    """Accept {"cpu_percent": {"warning": 75}} or {"cpu_percent.warning": 75}; return the flat form."""
    flat = {}
    for key, value in data.items():
        for level, v in (value.items() if isinstance(value, dict) else [(None, value)]):
            name = f"{key}.{level}" if level else key
            if name.rpartition(".")[2] not in ("warning", "critical") or \
                    isinstance(v, bool) or not isinstance(v, (int, float)):
                raise ValueError(f"Invalid threshold: {name}={v!r}")
            flat[name] = v
    return flat


def load_yaml(filename: str) -> dict:
    path = os.path.join(CONFIG_DIR, filename)
    if not os.path.exists(path):
        return {}
    with open(path) as f:
        return yaml.safe_load(f) or {}


def load_thresholds() -> dict:
    data = load_yaml("thresholds.yaml")
    return flatten_thresholds(data.get("thresholds", {}))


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
