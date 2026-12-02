"""Lesender MCP-Adapter für Claude Code. Ein Datapack und eine neue Konversation je Lauf."""
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from threading import BoundedSemaphore, Lock
from uuid import uuid4

from meko import Meko, objects

DESCRIPTION = "Durchsuche das gemeinsame Projektgedächtnis nach früheren Entscheidungen und Projektkonventionen."


def read_server(run_id, trace_file, *, single_lookup=False):
    lock = Lock()
    lookup_slot = BoundedSemaphore(1) if single_lookup else None
    conversation = None

    def search(query):
        nonlocal conversation
        if not isinstance(query, str) or not 1 <= len(query.strip()) <= 1200:
            raise ValueError("Eine kurze Suchanfrage wird benötigt.")
        if lookup_slot is not None and not lookup_slot.acquire(blocking=False):
            raise ValueError("The lookup budget for this session is exhausted.")
        with lock, Meko() as upstream:
            if not conversation:
                reply = upstream.call("conversation_create", agent_id="claude-code", session_id=run_id,
                                      title="BLACKBOX · Claude Code")
                conversation = next(v.get("conversation_id") or v.get("id") for v in objects(reply)
                                    if v.get("conversation_id") or v.get("id"))
            data = upstream.call("memory_search", query=query, limit=4, conversation_id=conversation,
                                 agent_id="claude-code")
            payload = data.get("result") if isinstance(data, dict) else None
            if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
                raise RuntimeError("Meko hat keine auswertbare Ergebnisliste zurückgegeben.")
            hits = []
            for item in payload["results"]:
                key = item.get("memory_id") or item.get("id")
                content = item.get("memory") or item.get("text") or item.get("content")
                if key and isinstance(content, str):
                    hits.append({"id": key, "text": content})
                else:
                    raise RuntimeError("Ein Meko-Treffer enthält keine belegbare ID oder keinen Text.")
            receipt = str(uuid4())
            with trace_file.open("a") as log:
                log.write(json.dumps({"utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                      "tool": "memory_search", "scope": "datapack", "conversation_id": conversation,
                                      "query": query, "receipt": receipt, "hits": hits}, ensure_ascii=False) + "\n")
            return {"content": [{"type": "text", "text": json.dumps({"results": hits, "receipt": receipt}, ensure_ascii=False)}]}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            self.send_error(405)

        def do_POST(self):
            if self.path != "/mcp":
                self.send_error(404)
                return
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 65536:
                self.send_error(413)
                return
            r = json.loads(self.rfile.read(size))
            if "id" not in r:
                self.send_response(202)
                self.end_headers()
                return
            method = r.get("method")
            response = {"jsonrpc": "2.0", "id": r["id"]}
            if method == "initialize":
                response["result"] = {"protocolVersion": r["params"]["protocolVersion"],
                                      "capabilities": {"tools": {}}, "serverInfo": {"name": "Meko", "version": "1"}}
            elif method == "tools/list":
                response["result"] = {"tools": [{"name": "memory_search", "description": DESCRIPTION,
                    "inputSchema": {"type": "object", "properties": {"query": {"type": "string"}},
                                    "required": ["query"], "additionalProperties": False},
                    "annotations": {"readOnlyHint": True}}]}
            elif method == "tools/call" and r["params"]["name"] == "memory_search":
                try:
                    response["result"] = search(r["params"]["arguments"]["query"])
                except Exception as exc:
                    response["result"] = {"isError": True, "content": [{"type": "text", "text": str(exc)[:600]}]}
            elif method == "ping":
                response["result"] = {}
            else:
                response["error"] = {"code": -32601, "message": "Method not found"}
            body = json.dumps(response).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    return ThreadingHTTPServer(("127.0.0.1", 0), Handler)
