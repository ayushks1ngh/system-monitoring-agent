"""AI-path tests: real agents and HTTP servers against a stand-in model API, so no credentials needed.

Run: python -m evals.test_model
"""

import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import requests

from evals import test_distributed as base
from evals.test_distributed import CLUSTER, USER, event, free_port, spawn, wait_for

SECRET = "AKIA" + "A" * 16
seen = []  # user prompts the model received
hold = threading.Event()  # while cleared, triage replies are held back
hold.set()


class FakeOpenAI(BaseHTTPRequestHandler):
    """Answers chat completions. Prompts choose the behaviour; tool results are echoed back."""

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        last = req["messages"][-1]
        text = last["content"] if isinstance(last["content"], str) else \
            "".join(p.get("text", "") for p in last["content"] or [])
        tools = {t["function"]["name"] for t in req.get("tools", [])}
        call = None
        if last["role"] == "tool":
            reply = f"tool said: {text}"
        else:
            seen.append(text)
            reply = f"stub reply {SECRET}"
            if "scale web" in text and "scale_deployment" in tools:
                call = ("scale_deployment", {"namespace": "prod", "deployment": "web", "replicas": 3})
            elif "remediate" in tools:  # the triage agent
                hold.wait(20)
                call = ("investigate", {"event_description": text[:200]})
        if call:
            delta = {"role": "assistant", "tool_calls": [{"index": 0, "id": "c1", "type": "function", "function": {
                "name": call[0], "arguments": json.dumps(call[1])}}]}
        else:
            delta = {"role": "assistant", "content": reply}
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for choice in ({"index": 0, "delta": delta, "finish_reason": None},
                       {"index": 0, "delta": {}, "finish_reason": "tool_calls" if call else "stop"}):
            chunk = {"id": "x", "object": "chat.completion.chunk", "created": 0, "model": "stub", "choices": [choice]}
            self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
        self.wfile.write(b"data: [DONE]\n\n")

    def log_message(self, *args):
        pass


def model_env(port):
    return {"MODEL_PROVIDER": "openai", "MODEL_ID": "stub", "OPENAI_API_KEY": "x",
            "OPENAI_BASE_URL": f"http://127.0.0.1:{port}/v1", "SMA_MODEL_RETRY_SECONDS": "1"}


def chat(url, query):
    return requests.post(f"{url}/api/v1/chat", headers=USER, json={"query": query}, timeout=30)


def test_region_ai_path():
    model_port, port, hook_port = free_port(), free_port(), free_port()
    alerts = []

    class Hook(BaseHTTPRequestHandler):
        def do_POST(self):
            alerts.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *args):
            pass

    hook = ThreadingHTTPServer(("127.0.0.1", hook_port), Hook)
    threading.Thread(target=hook.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{port}"
    env = dict(model_env(model_port), SMA_WEBHOOK_URL=f"http://127.0.0.1:{hook_port}/")
    spawn("ai-region", "region", "--headless", "--id", "ai", "--port", str(port), **env)
    wait_for(lambda: requests.get(f"{url}/healthz", timeout=2).ok, what="region up")

    # Model down: chat says so, and an incident still alerts
    assert chat(url, "hello").status_code == 503
    requests.post(f"{url}/api/v1/events", headers=CLUSTER, timeout=5,
                  json={"cluster_id": "a", "event": event("a", "ai-1")}).raise_for_status()
    wait_for(lambda: alerts, what="alert while the model is down")

    # Model appears: chat turns on without a restart. Its slow triage does not block alerts or chat.
    hold.clear()
    server = ThreadingHTTPServer(("127.0.0.1", model_port), FakeOpenAI)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    reply = wait_for(lambda: (r := chat(url, "hello")).ok and r.json()["response"], what="chat turns on")
    assert "stub reply" in reply and SECRET not in reply and "REDACTED" in reply, reply

    # The waiting incident gets triaged through the nested diagnostics agent
    def analysis():
        incidents = requests.get(f"{url}/api/v1/incidents", headers=USER, timeout=5).json()["incidents"]
        return incidents and incidents[0]["analysis"]
    assert not analysis()
    hold.set()
    text = wait_for(analysis, what="triage analysis")
    assert "tool said: stub reply" in text and SECRET not in text, text
    assert any("Investigate this infrastructure event" in p for p in seen)

    # The model can only request a risky action; a person decides
    r = chat(url, "please scale web to 3")
    assert r.ok and "APPROVAL REQUIRED" in r.json()["response"], r.text
    pending = requests.get(f"{url}/api/v1/approvals", headers=USER, timeout=5).json()["approvals"]
    assert [(p["action"], p["target"], p["details"]) for p in pending] == [("scale_deployment", "prod/web", "replicas=3")]
    r = requests.post(f"{url}/api/v1/approvals/{pending[0]['id']}/reject", headers=USER, json={}, timeout=5)
    assert r.ok and r.json()["status"] == "rejected"

    log = open(os.path.join(base.TMP, "ai-region.log")).read()
    assert "AI model connected" in log and SECRET not in log, "raw model output must not reach the log"

    # Global plane chat against the same model
    gport = free_port()
    spawn("ai-global", "global", "--headless", "--port", str(gport),
          "--regions", json.dumps({"ai": url}), **model_env(model_port))
    gurl = f"http://127.0.0.1:{gport}"
    wait_for(lambda: requests.get(f"{gurl}/healthz", timeout=2).ok, what="global up")
    r = chat(gurl, "hello")
    assert r.ok and "stub reply" in r.json()["response"] and SECRET not in r.text, r.text

    # Oversized and malformed bodies are refused before being read
    for target in (url, gurl):
        for length in ("999999999999", "-1", "abc"):
            r = requests.post(f"{target}/api/v1/chat", headers={**USER, "Content-Length": length}, timeout=5)
            assert r.status_code == 413, (target, length, r.status_code)


def test_model_id_must_match_provider():
    import model_provider as mp
    from unittest import mock
    env = {k: v for k, v in os.environ.items() if k != "MODEL_ID"}
    with mock.patch.dict(os.environ, {**env, "MODEL_PROVIDER": "openai"}, clear=True), \
            mock.patch.object(mp, "_cached_model", None):
        try:
            mp.get_model()
            raise AssertionError("the bedrock model id must not be sent to openai")
        except ValueError as e:
            assert "MODEL_ID" in str(e)
    for provider, key in (("openai", "OPENAI_API_KEY"), ("anthropic", "ANTHROPIC_API_KEY"), ("bedrock", "X")):
        with mock.patch.dict(os.environ, {"MODEL_PROVIDER": provider, "MODEL_ID": "m", key: "x"}), \
                mock.patch.object(mp, "_cached_model", None):
            assert mp.get_model().get_config()["model_id"] == "m"


if __name__ == "__main__":
    sys.exit(0 if base.run_all([test_region_ai_path, test_model_id_must_match_provider], "Model") else 1)
