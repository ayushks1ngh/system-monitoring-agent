"""Distributed-path tests: cluster -> region -> global, config push, approvals, rollback.

Run: python -m tests.test_distributed
"""

import hashlib
import hmac
import os
import socket
import subprocess
import sys
import tempfile
import time
import traceback
from types import SimpleNamespace as NS
from unittest import mock

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

TMP = tempfile.mkdtemp(prefix="sma-test-")
KEYS = {"SMA_USER_API_KEY": "test-user-key", "SMA_CLUSTER_API_KEY": "test-cluster-key"}
os.environ.update(KEYS, SMA_DATA_DIR=os.path.join(TMP, "self"), SMA_TMP_DIR=os.path.join(TMP, "tmpfiles"))
os.makedirs(os.environ["SMA_TMP_DIR"])

USER = {"X-API-Key": KEYS["SMA_USER_API_KEY"]}
CLUSTER = {"X-API-Key": KEYS["SMA_CLUSTER_API_KEY"]}
_procs = []


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def spawn(name, *args, **env):
    # No model credentials: the planes must work without an LLM.
    base = {k: v for k, v in os.environ.items() if not k.startswith(("AWS_", "OPENAI_", "ANTHROPIC_"))}
    base.update(AWS_EC2_METADATA_DISABLED="true", AWS_CONFIG_FILE="/nonexistent",
                AWS_SHARED_CREDENTIALS_FILE="/nonexistent", SMA_BIND_HOST="127.0.0.1", PYTHONUNBUFFERED="1",  # tests read the logs
                SMA_DATA_DIR=os.path.join(TMP, name), **env)
    log = open(os.path.join(TMP, name + ".log"), "a")
    p = subprocess.Popen([sys.executable, "main.py", *args], cwd=ROOT, env=base, stdout=log, stderr=log)
    _procs.append(p)
    return p


def wait_for(fn, seconds=25, what="condition"):
    end = time.time() + seconds
    while time.time() < end:
        try:
            value = fn()
            if value:
                return value
        except requests.RequestException:
            pass
        time.sleep(0.2)
    raise AssertionError(f"timed out waiting for {what}")


def stop(p):
    p.terminate()
    return p.wait(timeout=10)


def event(cluster, eid, category="network", severity="critical", ts=None):
    return {"event_id": eid, "timestamp": ts or time.time(), "type": "anomaly", "severity": severity,
            "category": category, "summary": f"{category}_percent at 95% (critical threshold 90%)",
            "source": {"cluster": cluster, "node": "n1"}, "metrics": {"metric": f"{category}_percent"}}


def test_end_to_end():
    r1, r2, g = free_port(), free_port(), free_port()
    region1 = spawn("r1", "region", "--id", "r1", "--port", str(r1), "--headless")
    region2 = spawn("r2", "region", "--id", "r2", "--port", str(r2), "--headless")
    u1, u2, ug = (f"http://127.0.0.1:{p}" for p in (r1, r2, g))
    for u in (u1, u2):
        wait_for(lambda: requests.get(u + "/healthz", timeout=2).ok, what="region up")
    glob = spawn("g", "global", "--headless", "--port", str(g), "--regions",
                 f'{{"r1": "{u1}", "r2": "{u2}"}}')
    # A cluster agent started with a region URL connects and heartbeats
    agent = spawn("c1", "cluster", "--id", "c1", "--region", u1)
    wait_for(lambda: "c1" in requests.get(u1 + "/api/v1/clusters", headers=USER, timeout=2).json()["clusters"],
             what="cluster heartbeat")

    # Auth is enforced on both keys
    assert requests.get(u1 + "/api/v1/health", timeout=5).status_code == 401
    assert requests.post(u1 + "/api/v1/heartbeat", json={}, headers=USER, timeout=5).status_code == 401
    assert requests.get(u1 + "/api/v1/audit?limit=abc", headers=USER, timeout=5).status_code == 200

    # "network" is a category the live agent never emits, so host load cannot interfere.
    # A lone event becomes an incident; another cluster's event joins it, even in a later batch
    def send(url, cluster, eid):
        r = requests.post(url + "/api/v1/events", headers=CLUSTER, timeout=5,
                          json={"cluster_id": cluster, "event": event(cluster, eid)})
        assert r.status_code == 200, r.text

    def sent(url):
        rows = requests.get(url + "/api/v1/incidents", headers=USER, timeout=5).json()["incidents"]
        return [i for i in rows if i["id"].startswith("evt-")]

    send(u1, "a", "evt-1")
    wait_for(lambda: len(sent(u1)) == 1, what="incident")
    send(u1, "b", "evt-2")
    wait_for(lambda: sent(u1)[0]["related_count"] >= 1, what="correlation across batches")
    assert len(sent(u1)) == 1
    send(u2, "z", "evt-3")
    wait_for(lambda: len(sent(u2)) == 1, what="second region incident")

    # Status reflects open incidents, not only cluster connections
    health = requests.get(u2 + "/api/v1/health", headers=USER, timeout=5).json()
    assert (health["region_status"], health["critical_incidents"]) == ("critical", 1), health
    assert health["ai_enabled"] is False

    # A person can close an incident once; it stays closed, is audited, and the problem can open a new one
    assert sent(u2)[0]["events"][0]["cluster"] == "z"
    close = u2 + "/api/v1/incidents/evt-3/close"
    assert requests.post(close, json={}, timeout=5).status_code == 401
    assert requests.post(close, headers={**USER, "X-User": "ana"}, json={}, timeout=5).ok
    assert sent(u2) == [] and requests.post(close, headers=USER, json={}, timeout=5).status_code == 404
    assert requests.get(u2 + "/api/v1/health", headers=USER, timeout=5).json()["critical_incidents"] == 0
    audit = requests.get(u2 + "/api/v1/audit", headers=USER, timeout=5).json()["entries"]
    assert any(e["action"] == "close_incident" and e["initiated_by"] == "user:ana" for e in audit)
    send(u2, "z", "evt-4")
    wait_for(lambda: [i["id"] for i in sent(u2)] == ["evt-4"], what="a repeat opens a new incident")

    # Global plane: endpoints work, and polling does not duplicate the cross-region incident
    for path in ("health", "regions", "incidents", "config"):
        r = requests.get(f"{ug}/api/v1/{path}", headers=USER, timeout=5)
        assert r.status_code == 200, (path, r.status_code, r.text)
    assert requests.post(ug + "/api/v1/config", headers=USER, timeout=10,
                         json={"thresholds": {"cpu_percent": {"warning": 61}}}).json()["ok"]
    assert requests.post(ug + "/api/v1/config", headers=USER, timeout=10,
                         json={"approved_actions": ["exec_arbitrary_command"]}).status_code == 502
    cfg = requests.get(u1 + "/api/v1/config?version=1", headers=CLUSTER, timeout=5).json()
    assert cfg["version"] == 2 and cfg["thresholds"]["cpu_percent.warning"] == 61, cfg

    # Region restart keeps incidents and config
    assert stop(region1) == 0, "region should exit cleanly on SIGTERM"
    region1 = spawn("r1", "region", "--id", "r1", "--port", str(r1), "--headless")
    wait_for(lambda: requests.get(u1 + "/healthz", timeout=2).ok, what="region restart")
    assert len(sent(u1)) == 1 and sent(u1)[0]["related_count"] >= 1
    assert requests.get(u1 + "/api/v1/config", headers=USER, timeout=5).json()["version"] == 2

    for p in (agent, glob, region1, region2):
        assert stop(p) == 0


def test_global_correlation_is_not_duplicated():
    from global_plane.correlator import CrossRegionCorrelator
    c = CrossRegionCorrelator()
    inc = {"id": "1", "summary": "cpu_percent at 95% (critical threshold 90%)", "severity": "critical"}
    for _ in range(3):
        c.ingest("r1", [inc]); c.ingest("r2", [inc]); c.correlate()
    assert len(c.get_recent()) == 1
    c.ingest("r3", [inc]); assert c.correlate() == []
    assert c.get_recent()[0].regions_affected == ["r1", "r2", "r3"]


def test_incident_repeats_and_expiry():
    from models import Event
    from region.correlator import CorrelationEngine
    import json
    make = lambda *a, **k: Event.from_json(json.dumps(event(*a, **k)))
    engine, incidents = CorrelationEngine(), []
    assert len(engine.absorb([make("a", "1")], incidents)) == 1
    incidents[0].last_seen -= 3000
    assert engine.absorb([make("a", "2")], incidents) == [] and len(incidents) == 1
    assert engine.expire(incidents) == [], "a repeat keeps the incident open"
    engine.absorb([make("esc", "3", category="disk", severity="warning")], incidents)
    assert len(engine.absorb([make("esc", "4", category="disk")], incidents)) == 1
    assert len(incidents) == 2 and incidents.pop().severity == "critical", "escalation joins the incident"
    incidents[0].last_seen -= 4000
    assert len(engine.expire(incidents)) == 1 and incidents == []


def _pod(name, restarts=0, waiting=None, app="web"):
    state = NS(waiting=NS(reason=waiting) if waiting else None)
    return NS(metadata=NS(name=name, namespace="prod", uid=name, labels={"app": app}),
              status=NS(init_container_statuses=None, container_statuses=[
                  NS(name="c", state=state, last_state=None, restart_count=restarts)]))


def test_kubernetes_collector():
    from cluster.collectors import KubernetesCollector
    from config_loader import load_thresholds
    api = mock.Mock()
    collector = KubernetesCollector(api=api)

    def run(*pods):
        api.list_pod_for_all_namespaces.return_value = NS(items=list(pods))
        return collector.collect(load_thresholds())

    # A high lifetime restart count alone is not an incident
    assert run(_pod("ok", restarts=50), _pod("bad")) == []
    events = run(_pod("ok", restarts=50), _pod("bad", restarts=5, waiting="CrashLoopBackOff"))
    assert {(e.source.pod, e.metrics["metric"], e.severity) for e in events} == {
        ("prod/bad", "CrashLoopBackOff", "critical"), ("prod/bad", "restarts", "critical")}
    assert run(_pod("bad", restarts=5, waiting="CrashLoopBackOff")) == [], "repeat is held back"


def test_docker_collector():
    from cluster.collectors import DockerCollector
    make = lambda name, state: NS(id=name, name=name, attrs={"State": state, "RestartCount": 0, "Config": {}})
    client = mock.Mock()
    client.containers.list.return_value = [
        make("fine", {"Status": "running"}), make("sick", {"Status": "running", "Health": {"Status": "unhealthy"}}),
        make("loop", {"Status": "restarting"})]
    events = DockerCollector(client=client).collect({})
    assert {(e.source.pod, e.severity) for e in events} == {("sick", "warning"), ("loop", "critical")}


def test_unrelated_pods_are_separate_incidents():
    from models import Event, EventSource
    from region.correlator import CorrelationEngine
    make = lambda cluster, svc: Event(type="anomaly", severity="critical", category="pod", summary="x",
                                      source=EventSource(cluster=cluster, service=svc, pod=f"prod/{svc}"))
    incidents = []
    CorrelationEngine().absorb([make("n1", "web"), make("n2", "db"), make("n2", "web")], incidents)
    assert sorted(len(i.related) for i in incidents) == [0, 1]


def test_allowlist_is_config_driven():
    from agents import remediation
    from plugins import approvals, safety
    core = mock.Mock()
    with mock.patch.object(remediation, "_load_kube", return_value=NS(CoreV1Api=lambda: core)):
        try:
            safety.set_auto_approved([])
            assert "APPROVAL REQUIRED" in remediation.restart_pod(namespace="a", pod_name="p")
            core.delete_namespaced_pod.assert_not_called()
            approvals.resolve(approvals.list_pending()[0]["id"], approve=False, by="tester")
            safety.set_auto_approved(None)
            assert "deleted" in remediation.restart_pod(namespace="a", pod_name="p")
            core.delete_namespaced_pod.assert_called_once()
        finally:
            safety.set_auto_approved(None)


def test_response_loop_alerts_and_stores_analysis():
    from models import Event
    from region import plane as rp
    import json
    p = rp.RegionPlane(region_id="resp", api_port=0)
    p._running = True
    triage = mock.Mock(return_value="root cause: test")
    with mock.patch.object(p, "_build_triage_agent", return_value=triage), \
            mock.patch.object(rp, "ping_model"), mock.patch.object(p, "_build_chat_agent"), \
            mock.patch.object(rp, "send_incident_alert") as alert:
        p._start_workers()
        for eid in ("resp-1", "resp-2"):  # the second only repeats the first
            p.aggregator.ingest("a", Event.from_json(json.dumps(event("a", eid))))
        wait_for(lambda: p.incidents and p.incidents[0].analysis, what="analysis")
        p._running = False
    assert alert.call_count == 1
    restored = rp.RegionPlane(region_id="resp", api_port=0).incidents
    assert len(restored) == 1 and restored[0].analysis == "root cause: test" and restored[0].alerted


def _rs(revision, image, uid="dep-uid"):
    return NS(metadata=NS(annotations={"deployment.kubernetes.io/revision": str(revision)},
                          owner_references=[NS(uid=uid)]),
              spec=NS(template=NS(metadata=NS(labels={"app": "x", "pod-template-hash": "h"}), image=image)))


def test_rollback_needs_approval_and_restores_previous_revision():
    from agents import remediation
    from plugins import approvals
    dep = NS(metadata=NS(uid="dep-uid", annotations={"deployment.kubernetes.io/revision": "3"}),
             spec=NS(template=NS(image="v3")))
    apps = mock.Mock()
    apps.read_namespaced_deployment.return_value = dep
    apps.list_namespaced_replica_set.return_value = NS(
        items=[_rs(1, "v1"), _rs(3, "v3"), _rs(2, "v2"), _rs(2, "other", uid="someone-else")])
    with mock.patch.object(remediation, "_load_kube", return_value=NS(AppsV1Api=lambda: apps)):
        msg = remediation.rollback_deploy(namespace="prod", deployment="web")
        assert "APPROVAL REQUIRED" in msg
        apps.replace_namespaced_deployment.assert_not_called()
        aid = approvals.list_pending()[0]["id"]
        out = approvals.resolve(aid, approve=True, by="tester")
        assert out["ok"], out
        body = apps.replace_namespaced_deployment.call_args.kwargs["body"]
        assert body.spec.template.image == "v2"
        assert "pod-template-hash" not in body.spec.template.metadata.labels
        assert not approvals.resolve(aid, approve=True, by="tester")["ok"], "approval must be single use"

        apps.list_namespaced_replica_set.return_value = NS(items=[])
        remediation.rollback_deploy(namespace="prod", deployment="other")
        out = approvals.resolve(approvals.list_pending()[0]["id"], approve=True, by="tester")
        assert not out["ok"] and "no earlier revision" in out["error"], "a failed action must not report ok"

        remediation.scale_deployment(namespace="prod", deployment="web", replicas=5)
        aid = approvals.list_pending()[0]["id"]
        assert approvals.resolve(aid, approve=False, by="tester")["status"] == "rejected"
        apps.patch_namespaced_deployment_scale.assert_not_called()


def test_slack_signature():
    from tools.slack_bot import verify_signature
    ts, body = str(int(time.time())), b"payload=x"
    sig = "v0=" + hmac.new(b"s", b"v0:" + ts.encode() + b":" + body, hashlib.sha256).hexdigest()
    assert verify_signature("s", ts, body, sig)
    assert not verify_signature("s", ts, b"payload=y", sig)
    assert not verify_signature("", ts, body, sig)
    assert not verify_signature("s", "1", body, sig)


def test_slack_approve_button():
    import json
    from urllib.parse import urlencode
    from plugins import approvals
    from tools.slack_bot import handle_interaction
    ran = []
    aid = approvals.request_approval("scale_deployment", "prod/x", "replicas=1", lambda: ran.append(1) or "scaled")
    raw = urlencode({"payload": json.dumps({"actions": [{"action_id": "approve_remediation", "value": aid}],
                                            "user": {"name": "ana"}})}).encode()
    ts = str(int(time.time()))
    sig = "v0=" + hmac.new(b"s", b"v0:" + ts.encode() + b":" + raw, hashlib.sha256).hexdigest()
    with mock.patch.dict(os.environ, SLACK_SIGNING_SECRET="s"):
        assert handle_interaction({"X-Slack-Request-Timestamp": ts, "X-Slack-Signature": "v0=bad"}, raw)[0] == 401
        assert ran == []
        status, body = handle_interaction({"X-Slack-Request-Timestamp": ts, "X-Slack-Signature": sig}, raw)
    assert (status, body["text"], ran) == (200, "scaled", [1])


def test_tmp_cleanup_only_removes_old_regular_files():
    from plugins.cleanup import clear_old_tmp_files
    root = tempfile.mkdtemp(dir=TMP)
    paths = {n: os.path.join(root, n) for n in ("old", "new", "sock", "link")}
    for n in ("old", "new"):
        open(paths[n], "w").write("x")
    s = socket.socket(socket.AF_UNIX); s.bind(paths["sock"])
    os.symlink(paths["new"], paths["link"])
    past = time.time() - 7200
    for n in ("old", "sock"):
        os.utime(paths[n], (past, past))
    clear_old_tmp_files(0, root=root)
    s.close()
    assert sorted(os.listdir(root)) == ["link", "new", "sock"]


def test_keyless_bind_is_local_only():
    from plugins import auth
    with mock.patch.object(auth, "USER_API_KEY", ""):
        assert auth.bind_host() == "127.0.0.1"
    assert auth.bind_host() == "0.0.0.0"


def run_all(tests=None, label="Distributed"):
    tests = tests or [v for k, v in globals().items() if k.startswith("test_")]
    failed = 0
    for t in tests:
        try:
            t()
            print(f"✅ {t.__name__} passed")
        except Exception:
            failed += 1
            print(f"❌ {t.__name__} FAILED")
            traceback.print_exc()
    for p in _procs:
        if p.poll() is None:
            p.kill()
    if failed:
        for f in sorted(os.listdir(TMP)):
            if f.endswith(".log"):
                print(f"--- {f}\n" + open(os.path.join(TMP, f)).read()[-1500:])
    print(f"\n{label}: {len(tests) - failed} passed, {failed} failed, {len(tests)} total")
    return failed == 0


if __name__ == "__main__":
    sys.exit(0 if run_all() else 1)
