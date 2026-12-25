"""Shared streaming HTTP proxy to toggle DeepSeek thinking modes cleanly for Claude Code."""
import http.client
import http.server
import json
import pathlib
import ssl
import threading
import urllib.parse

CFG = json.loads((pathlib.Path.home() / ".claude" / "settings.json").read_text(encoding="utf-8"))["env"]
UPSTREAM_PARSED = urllib.parse.urlparse(CFG["ANTHROPIC_BASE_URL"].rstrip("/"))
UPSTREAM_HOST = UPSTREAM_PARSED.hostname
UPSTREAM_PORT = UPSTREAM_PARSED.port or (443 if UPSTREAM_PARSED.scheme == "https" else 80)
UPSTREAM_BASE_PATH = UPSTREAM_PARSED.path.rstrip("/")
IS_HTTPS = UPSTREAM_PARSED.scheme == "https"

THINK_SERVER_JS = str(pathlib.Path(__file__).resolve().parents[1] / "mcp" / "think-tool" / "server.mjs")

ALL_MODES = {
    "A_max": {
        "id": "A_max",
        "label": "思考=max (原生)",
        "proxy_spec": {},
        "use_think_tool": False,
        "effort": "max",
    },
    "A_high": {
        "id": "A_high",
        "label": "思考=high (原生)",
        "proxy_spec": {"thinking": {"type": "enabled"}, "output_config": {"effort": "high"}},
        "use_think_tool": False,
        "effort": "high",
    },
    "A_low": {
        "id": "A_low",
        "label": "思考=low (原生)",
        "proxy_spec": {"thinking": {"type": "enabled"}, "output_config": {"effort": "low"}},
        "use_think_tool": False,
        "effort": "low",
    },
    "B_disabled_think_tool": {
        "id": "B_disabled_think_tool",
        "label": "不开思考 + 思考工具",
        "proxy_spec": {"thinking": {"type": "disabled"}, "pop_output_config": True},
        "use_think_tool": True,
        "effort": None,
    },
    "C_disabled_baseline": {
        "id": "C_disabled_baseline",
        "label": "不开思考 (无思考工具)",
        "proxy_spec": {"thinking": {"type": "disabled"}, "pop_output_config": True},
        "use_think_tool": False,
        "effort": None,
    },
}

TWO_MODES = [ALL_MODES["A_max"], ALL_MODES["B_disabled_think_tool"]]


class StreamingEvalProxy:
    def __init__(self):
        self.modes = {}
        self.req_logs = {}
        self._lock = threading.Lock()
        parent = self

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def do_POST(self):
                parts = self.path.split("/", 3)
                if len(parts) >= 4 and parts[1] == "m":
                    run_key = parts[2]
                    upstream_path = UPSTREAM_BASE_PATH + "/" + parts[3]
                else:
                    run_key = "default"
                    upstream_path = UPSTREAM_BASE_PATH + self.path

                n = int(self.headers.get("Content-Length", 0))
                raw = self.rfile.read(n)
                body = json.loads(raw)
                spec = parent.modes.get(run_key, {})

                if "thinking" in spec:
                    body["thinking"] = spec["thinking"]
                if spec.get("pop_output_config"):
                    body.pop("output_config", None)
                if "output_config" in spec:
                    body["output_config"] = spec["output_config"]

                out_raw = json.dumps(body).encode("utf-8")
                with parent._lock:
                    parent.req_logs.setdefault(run_key, []).append({
                        "sent_thinking": body.get("thinking"),
                        "sent_output_config": body.get("output_config"),
                        "tool_names": [t.get("name") for t in body.get("tools", [])],
                    })

                headers = {
                    k: v
                    for k, v in self.headers.items()
                    if k.lower() not in ("host", "content-length", "accept-encoding", "connection", "transfer-encoding")
                }
                headers["Host"] = UPSTREAM_HOST
                headers["Content-Length"] = str(len(out_raw))
                headers["Connection"] = "close"

                conn = None
                try:
                    if IS_HTTPS:
                        conn = http.client.HTTPSConnection(
                            UPSTREAM_HOST, UPSTREAM_PORT, timeout=360, context=ssl.create_default_context()
                        )
                    else:
                        conn = http.client.HTTPConnection(UPSTREAM_HOST, UPSTREAM_PORT, timeout=360)
                    conn.request("POST", upstream_path, body=out_raw, headers=headers)
                    resp = conn.getresponse()

                    self.send_response(resp.status)
                    is_stream = "text/event-stream" in (resp.getheader("Content-Type") or "").lower()
                    for k, v in resp.getheaders():
                        if k.lower() in ("transfer-encoding", "connection", "content-encoding", "content-length"):
                            continue
                        self.send_header(k, v)
                    self.send_header("Transfer-Encoding", "chunked")
                    self.send_header("Connection", "close")
                    self.end_headers()

                    while True:
                        chunk = resp.read(1024 if is_stream else 8192)
                        if not chunk:
                            break
                        self.wfile.write(f"{len(chunk):x}\r\n".encode("ascii"))
                        self.wfile.write(chunk)
                        self.wfile.write(b"\r\n")
                        self.wfile.flush()
                    self.wfile.write(b"0\r\n\r\n")
                    self.wfile.flush()
                except Exception:
                    pass
                finally:
                    if conn:
                        try:
                            conn.close()
                        except Exception:
                            pass

        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def register(self, run_key: str, spec: dict) -> str:
        self.modes[run_key] = spec
        return f"http://127.0.0.1:{self.port}/m/{run_key}"

    def close(self):
        self.srv.shutdown()


def parse_claude_stream_json(stdout: str) -> dict:
    native_think_chars = 0
    think_tool_calls = 0
    think_tool_chars = 0
    other_tool_calls = []
    final_texts = []
    num_turns = 0
    in_toks = 0
    cache_read_toks = 0
    out_toks = 0
    cost_usd = 0.0
    api_err = None

    for ln in stdout.splitlines():
        if not ln.startswith("{"):
            continue
        try:
            d = json.loads(ln)
        except Exception:
            continue
        t = d.get("type")
        if t == "assistant":
            for b in d.get("message", {}).get("content", []):
                bt = b.get("type")
                if bt == "thinking":
                    native_think_chars += len(b.get("thinking", ""))
                elif bt == "tool_use":
                    name = b.get("name", "")
                    if name.endswith("__think") or name == "think":
                        think_tool_calls += 1
                        inp = b.get("input", {})
                        thought = inp.get("thought", "") if isinstance(inp, dict) else str(inp)
                        think_tool_chars += len(thought)
                    else:
                        other_tool_calls.append({"name": name, "input": b.get("input", {})})
                elif bt == "text":
                    final_texts.append(b.get("text", ""))
        elif t == "result":
            num_turns = d.get("num_turns", 0)
            for mv in d.get("modelUsage", {}).values():
                in_toks += mv.get("inputTokens", 0)
                cache_read_toks += mv.get("cacheReadInputTokens", 0)
                out_toks += mv.get("outputTokens", 0)
                cost_usd += mv.get("costUSD", 0.0)
            if d.get("is_error"):
                api_err = str(d.get("result", ""))[:300]

    return {
        "native_think_chars": native_think_chars,
        "think_tool_calls": think_tool_calls,
        "think_tool_chars": think_tool_chars,
        "other_tool_calls": other_tool_calls,
        "combined_text": "\n".join(final_texts),
        "num_turns": num_turns,
        "input_tokens": in_toks,
        "cache_read_tokens": cache_read_toks,
        "output_tokens": out_toks,
        "cost_usd": round(cost_usd, 6),
        "api_err": api_err,
    }
