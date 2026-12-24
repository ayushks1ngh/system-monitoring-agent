"""Evaluation suite for the system monitoring agent.

Tests agent accuracy on common scenarios:
- Health check produces correct metrics
- Anomaly detection triggers on known bad inputs
- Triage classifies severity correctly
- Safety blocks destructive commands
- Secrets are redacted from output

Run: python -m tests.test_agent
"""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from detector import AnomalyDetector
from plugins.safety import check_safety
from plugins.secrets_scanner import redact, has_secrets
from config_loader import load_thresholds


def test_threshold_detection():
    """Anomaly detector fires on high CPU."""
    detector = AnomalyDetector(load_thresholds())
    events = detector.check({"cpu_percent": 95.0, "memory_percent": 50.0,
                             "disk_percent": 50.0, "load_per_core": 0.2})
    assert any(e.category == "cpu" and e.severity == "critical" for e in events), \
        "Should detect critical CPU anomaly at 95%"
    print("✅ test_threshold_detection passed")


def test_threshold_no_false_positive():
    """Anomaly detector does NOT fire on normal metrics."""
    detector = AnomalyDetector(load_thresholds())
    events = detector.check({"cpu_percent": 30.0, "memory_percent": 40.0,
                             "disk_percent": 30.0, "load_per_core": 0.2})
    assert len(events) == 0, f"Should not fire on normal metrics, got {events}"
    print("✅ test_threshold_no_false_positive passed")


def test_safety_blocks_destructive():
    """Safety plugin blocks destructive commands."""
    action, _ = check_safety("delete_namespace", {})
    assert action == "block", "Should block delete_namespace"

    action, _ = check_safety("restart_pod", {"namespace": "default", "pod_name": "test"})
    assert action == "proceed", "Should allow restart_pod"

    action, _ = check_safety("scale_deployment", {"namespace": "prod"})
    assert action == "approve", "Should require approval for scale_deployment"
    print("✅ test_safety_blocks_destructive passed")


def test_safety_blocks_patterns():
    """Safety plugin blocks destructive input patterns."""
    action, _ = check_safety("some_tool", {"cmd": "kubectl delete namespace production"})
    assert action == "block", "Should block kubectl delete namespace"

    action, _ = check_safety("some_tool", {"cmd": "DROP TABLE users"})
    assert action == "block", "Should block DROP TABLE"

    action, _ = check_safety("some_tool", {"cmd": "ls -la /tmp"})
    assert action == "proceed", "Should allow safe commands"
    print("✅ test_safety_blocks_patterns passed")


def test_secrets_redaction():
    """Secrets scanner redacts known secret patterns."""
    text_with_aws = "Key: AKIAIOSFODNN7EXAMPLE"
    assert has_secrets(text_with_aws), "Should detect AWS key"
    redacted = redact(text_with_aws)
    assert "AKIAIOSFODNN7EXAMPLE" not in redacted, "Should redact AWS key"

    text_with_jwt = "token: eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abc123"
    assert has_secrets(text_with_jwt), "Should detect JWT"

    clean_text = "CPU is at 42% and memory is at 71%"
    assert not has_secrets(clean_text), "Should not flag clean text"
    print("✅ test_secrets_redaction passed")


def test_deduplication():
    """Anomaly detector deduplicates repeated alerts."""
    detector = AnomalyDetector(load_thresholds())
    events1 = detector.check({"cpu_percent": 95.0, "memory_percent": 50.0,
                              "disk_percent": 50.0, "load_per_core": 0.2})
    events2 = detector.check({"cpu_percent": 95.0, "memory_percent": 50.0,
                              "disk_percent": 50.0, "load_per_core": 0.2})
    assert len(events1) > 0, "First check should fire"
    assert len(events2) == 0, "Second check should be deduped (within cooldown)"
    print("✅ test_deduplication passed")


def test_load_and_cpu_are_independent():
    """Load is judged per core, and a load alert does not silence a CPU alert."""
    detector = AnomalyDetector(load_thresholds())
    base = {"memory_percent": 50.0, "disk_percent": 50.0}
    events = detector.check({**base, "cpu_percent": 95.0, "load_per_core": 3.5})
    assert sorted(e.metrics["metric"] for e in events) == ["cpu_percent", "load_per_core"], events
    assert "3.50 (" in next(e.summary for e in events if e.metrics["metric"] == "load_per_core")
    print("✅ test_load_and_cpu_are_independent passed")


def test_event_serialization():
    """Events serialize and deserialize correctly."""
    from models import Event, EventSource
    event = Event(
        type="anomaly", severity="critical", category="cpu",
        summary="CPU at 95%", source=EventSource(cluster="test", node="node1"),
        metrics={"current_value": 95.0},
    )
    json_str = event.to_json()
    restored = Event.from_json(json_str)
    assert restored.severity == "critical"
    assert restored.source.cluster == "test"
    assert restored.metrics["current_value"] == 95.0
    print("✅ test_event_serialization passed")


def test_rbac():
    """RBAC permission checks work correctly."""
    from plugins.rbac import check_permission, Permission
    # Admin should have all permissions
    assert check_permission("admin", Permission.CONFIG_WRITE), "Admin should have config:write"
    assert check_permission("admin", Permission.MANAGE_USERS), "Admin should have manage:users"
    # Oncall (operator) should have approve but not manage
    assert check_permission("oncall", Permission.APPROVE), "Operator should have approve"
    assert not check_permission("oncall", Permission.MANAGE_USERS), "Operator should not manage users"
    # Unknown user defaults to viewer
    assert check_permission("unknown_user", Permission.READ_HEALTH), "Viewer can read health"
    assert not check_permission("unknown_user", Permission.CHAT_FULL), "Viewer cannot chat full"
    print("✅ test_rbac passed")


def run_all():
    tests = [
        test_threshold_detection,
        test_threshold_no_false_positive,
        test_safety_blocks_destructive,
        test_safety_blocks_patterns,
        test_secrets_redaction,
        test_deduplication,
        test_load_and_cpu_are_independent,
        test_event_serialization,
        test_rbac,
    ]
    passed = 0
    failed = 0
    for test in tests:
        try:
            test()
            passed += 1
        except Exception as e:
            print(f"❌ {test.__name__} FAILED: {e}")
            failed += 1

    print(f"\n{'='*40}")
    print(f"Results: {passed} passed, {failed} failed, {len(tests)} total")
    return failed == 0


if __name__ == "__main__":
    success = run_all()
    sys.exit(0 if success else 1)
