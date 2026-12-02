"""Limit lookup to one round in a local Claude Code session. Never edit its message history."""
from hashlib import sha256
from itertools import count
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from threading import Lock

TOOL = "mcp__meko__memory_search"
HOP_HEADERS = {"connection", "transfer-encoding", "keep-alive", "trailer", "upgrade",
               "proxy-authenticate", "proxy-authorization", "te", "content-length", "host"}


def budgeted_request(body):
    messages = body.get("messages", [])
    used = set()
    replies = set()
    for message in messages:
        blocks = message.get("content")
        if not isinstance(blocks, list):
            continue
        for block in blocks:
            if not isinstance(block, dict):
                continue
            if message.get("role") == "assistant" and block.get("type") == "tool_use" and block.get("name") == TOOL:
                used.add(block["id"])
            if message.get("role") == "user" and block.get("type") == "tool_result" and block.get("tool_use_id") in used:
                replies.add(block["tool_use_id"])
    after = dict(body)
    if replies:
        # The local llama server's Anthropic adapter advertises only the tools in this field.
        after.pop("tools", None)
        after.pop("tool_choice", None)
    return after, {"completed_searches": len(replies), "answered_call_ids": sorted(replies), "from_tools": len(body.get("tools") or []),
                   "to_tools": len(after.get("tools") or []),
                   "history_sha256": sha256(json.dumps(messages,ensure_ascii=False,sort_keys=True).encode()).hexdigest()}


def budget_server(model_port, log):
    lock = Lock()
    request_ids = count(1)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            if self.path.split("?")[0] not in {"/v1/messages", "/v1/messages/count_tokens"}:
                self.send_error(404)
                return
            size = int(self.headers.get("Content-Length", 0))
            if not 0 < size <= 4_000_000:
                self.send_error(413)
                return
            with lock:
                index = next(request_ids)
            original = json.loads(self.rfile.read(size))
            revised, event = budgeted_request(original)
            event["request_index"] = index
            event["endpoint"] = self.path.split("?")[0]
            event["upstream_status"] = None
            upstream = HTTPConnection("127.0.0.1", model_port, timeout=720)
            try:
                headers = {k:v for k,v in self.headers.items() if k.lower() not in HOP_HEADERS}
                upstream.request("POST", self.path, body=json.dumps(revised).encode(), headers=headers)
                response = upstream.getresponse()
                event["upstream_status"] = response.status
                self.send_response(response.status)
                for key, value in response.getheaders():
                    if key.lower() not in HOP_HEADERS:
                        self.send_header(key, value)
                self.send_header("Connection", "close")
                self.end_headers()
                while True:
                    chunk = response.read1(16384)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                pass
            finally:
                upstream.close()
                with lock, log.open("a") as f:
                    f.write(json.dumps(event)+"\n")

    return ThreadingHTTPServer(("127.0.0.1", 0), Handler)
