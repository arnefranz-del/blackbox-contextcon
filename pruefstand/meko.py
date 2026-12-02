"""Gezielte Meko-Aufrufe über den angemeldeten Codex-App-Server. Kein Modellaufruf."""
import json
import os
from pathlib import Path
import subprocess
import time

ROOT = Path(__file__).resolve().parents[1]
PACK = os.environ.get("BLACKBOX_MEKO_DATAPACK_ID", "")
SERVER = os.environ.get("BLACKBOX_MEKO_SERVER", "meko")
CODEX = os.environ.get("BLACKBOX_CODEX", "codex")


def unpack(value):
    if isinstance(value, str) and value.lstrip().startswith(("{", "[")):
        try:
            return unpack(json.loads(value))
        except ValueError:
            return value
    if isinstance(value, list):
        return [unpack(item) for item in value]
    if isinstance(value, dict):
        return {key: unpack(item) for key, item in value.items()}
    return value


def objects(value):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from objects(child)
    elif isinstance(value, list):
        for child in value:
            yield from objects(child)


class Meko:
    def __enter__(self):
        if not PACK:
            raise ValueError("Set BLACKBOX_MEKO_DATAPACK_ID for a live run")
        self.process = subprocess.Popen(
            [CODEX, "app-server", "--listen", "stdio://"], cwd=ROOT, text=True,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        )
        self.sequence = 0
        try:
            self.rpc("initialize", {"clientInfo": {"name": "blackbox", "version": "1"},
                                    "capabilities": {"experimentalApi": True}})
            self.send({"method": "initialized"})
            result = self.rpc("thread/start", {"cwd": str(ROOT), "ephemeral": True,
                                               "sandbox": "read-only", "approvalPolicy": "never"})
            self.thread = result["thread"]["id"]
            for _ in range(12):
                data = self.rpc("mcpServerStatus/list", {"threadId": self.thread,
                                "serverName": SERVER, "detail": "toolsAndAuthOnly"})["data"]
                if any(server["name"] == SERVER and server.get("tools") for server in data):
                    return self
                time.sleep(1)
            raise RuntimeError("Meko meldet keine verfügbaren Werkzeuge.")
        except BaseException:
            self.close()
            raise

    def close(self):
        self.process.terminate()
        try:
            self.process.wait(5)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()

    def __exit__(self, *_):
        self.close()

    def send(self, request):
        self.process.stdin.write(json.dumps({"jsonrpc": "2.0", **request}) + "\n")
        self.process.stdin.flush()

    def rpc(self, method, params):
        self.sequence += 1
        self.send({"id": self.sequence, "method": method, "params": params})
        for line in self.process.stdout:
            reply = json.loads(line)
            if reply.get("id") == self.sequence and "method" not in reply:
                if "error" in reply:
                    raise RuntimeError(str(reply["error"]))
                return reply["result"]
        raise RuntimeError("Codex-Verbindung unterbrochen")

    def call(self, tool, **args):
        reply = self.rpc("mcpServer/tool/call", {"threadId": self.thread, "server": SERVER,
                         "tool": tool, "arguments": {**args, "datapack_id": PACK}})
        result = unpack(reply.get("structuredContent") or reply.get("content"))
        errors = [obj["error"] for obj in objects(result) if obj.get("error")]
        if reply.get("isError") or errors:
            raise RuntimeError(str(errors or result)[:1200])
        return result
