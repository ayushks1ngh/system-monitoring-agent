"""Integration tests — API endpoints, event flow, config validation."""

import sys
import os
import json
import tempfile
import time
import threading
import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["SMA_DATA_DIR"] = tempfile.mkdtemp(prefix="sma-test-")  # never touch real state


def _start_region(port):
    from region.plane import RegionPlane
    plane = RegionPlane(region_id="test", api_port=port)
    plane._running = True
    plane._start_api_server()
    threading.Thread(target=plane._process_events_loop, daemon=True).start()
    return plane


def test_region_health_endpoint():
    port = 18081
    plane = _start_region(port)
    time.sleep(1)
    resp = requests.get(f"http://localhost:{port}/api/v1/health")
    assert resp.status_code == 200
    data = resp.json()
    assert "region_status" in data
    assert "clusters_total" in data
    plane._running = False
    print("✅ test_region_health_endpoint passed")


def test_region_healthz():
    port = 18082
    plane = _start_region(port)
    time.sleep(1)
    resp = requests.get(f"http://localhost:{port}/healthz")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"
    plane._running = False
    print("✅ test_region_healthz passed")


def test_event_ingestion():
    port = 18083
    plane = _start_region(port)
    time.sleep(1)
    event = {
        "cluster_id": "test-cluster",
        "event": {
            "event_id": "int-test-1", "timestamp": time.time(),
            "type": "anomaly", "severity": "warning", "category": "cpu",
            "summary": "Test CPU alert", "source": {"cluster": "test-cluster", "region": "test", "node": "n1", "service": "", "pod": ""},
            "metrics": {"current_value": 80}, "context": {}, "detection_method": "threshold", "remediation": {},
        },
    }
    resp = requests.post(f"http://localhost:{port}/api/v1/events",
                         json=event, headers={"Content-Type": "application/json"})
    assert resp.status_code == 200
    assert resp.json()["ok"] is True
    plane._running = False
    print("✅ test_event_ingestion passed")


def test_event_validation_rejects_bad_input():
    port = 18084
    plane = _start_region(port)
    time.sleep(1)
    # Missing cluster_id
    resp = requests.post(f"http://localhost:{port}/api/v1/events",
                         json={"event": {}}, headers={"Content-Type": "application/json"})
    assert resp.status_code == 400
    # Missing event
    resp = requests.post(f"http://localhost:{port}/api/v1/events",
                         json={"cluster_id": "x"}, headers={"Content-Type": "application/json"})
    assert resp.status_code == 400
    plane._running = False
    print("✅ test_event_validation_rejects_bad_input passed")


def test_heartbeat_and_clusters():
    port = 18085
    plane = _start_region(port)
    time.sleep(1)
    requests.post(f"http://localhost:{port}/api/v1/heartbeat",
                  json={"cluster_id": "c1", "timestamp": time.time(), "status": "healthy", "pending_events": 0})
    resp = requests.get(f"http://localhost:{port}/api/v1/clusters")
    data = resp.json()
    assert "c1" in data["clusters"]
    assert data["clusters"]["c1"]["status"] == "healthy"
    plane._running = False
    print("✅ test_heartbeat_and_clusters passed")


def test_config_validation():
    from config_loader import validate_config
    errors = validate_config()
    assert isinstance(errors, list)
    print(f"✅ test_config_validation passed (errors: {errors})")


def test_incident_store():
    from tools.incident_store import save_incident, search_past_incidents
    save_incident("int-test-inc", "warning", "cpu", "Test incident", root_cause="test cause")
    results = search_past_incidents("Test incident")
    assert len(results) > 0
    assert results[0]["summary"] == "Test incident"
    print("✅ test_incident_store passed")


def run_all():
    tests = [
        test_config_validation,
        test_incident_store,
        test_region_health_endpoint,
        test_region_healthz,
        test_event_ingestion,
        test_event_validation_rejects_bad_input,
        test_heartbeat_and_clusters,
    ]
    passed = failed = 0
    for test in tests:
        try:
            test()
            passed += 1
        except Exception as e:
            print(f"❌ {test.__name__} FAILED: {e}")
            failed += 1

    print(f"\n{'='*40}")
    print(f"Integration: {passed} passed, {failed} failed, {len(tests)} total")
    return failed == 0


if __name__ == "__main__":
    success = run_all()
    sys.exit(0 if success else 1)
