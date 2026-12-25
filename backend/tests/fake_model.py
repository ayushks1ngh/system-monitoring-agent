"""Stand-in for an OpenAI-compatible model API, used by scripts/e2e.sh. Run: python -m tests.fake_model"""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Handler(BaseHTTPRequestHandler):
    """Echoes prompts and tool results. "roll back" makes it request a rollback of demo/shop."""

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        last = req["messages"][-1]
        content = last["content"]
        text = content if isinstance(content, str) else "".join(p.get("text", "") for p in content or [])
        tools = {t["function"]["name"] for t in req.get("tools", [])}
        finish = "stop"
        if last["role"] == "tool":
            delta = {"content": f"tool said: {text[:300]}"}
        elif "roll back" in text and "rollback_deploy" in tools:
            finish = "tool_calls"
            delta = {"tool_calls": [{"index": 0, "id": "c1", "type": "function", "function": {
                "name": "rollback_deploy", "arguments": json.dumps({"namespace": "demo", "deployment": "shop"})}}]}
        else:
            delta = {"content": f"**Model reply:** {text[:300]}"}
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for choice in ({"index": 0, "delta": {"role": "assistant", **delta}, "finish_reason": None},
                       {"index": 0, "delta": {}, "finish_reason": finish}):
            chunk = {"id": "x", "object": "chat.completion.chunk", "created": 0, "model": "fake", "choices": [choice]}
            self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
        self.wfile.write(b"data: [DONE]\n\n")

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8000), Handler).serve_forever()
