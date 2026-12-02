"""Öffentliche Kennzahlen aus getrenntem Client- und Meko-Protokoll."""
import json
from hashlib import sha256


def logs(path):
    return [json.loads(line) for line in path.read_text().splitlines()] if path.is_file() else []


def abrufe(lauf, memory_id):
    client = logs(lauf / "client.jsonl")
    service = logs(lauf / "meko.jsonl")
    verified = []
    used = set()
    for call in client:
        if call.get("name") != "mcp__meko__memory_search":
            continue
        query = call.get("anfrage", {}).get("query")
        result = next((e for e in client if e["typ"] == "tool_result" and e["id"] == call["id"]), {})
        hit = next((r for r in service if r["query"] == query and r.get("receipt") == result.get("receipt") and
                    r.get("receipt") and r["receipt"] not in used and
                    any(item["id"] == memory_id for item in r["hits"])), {})
        if not hit or memory_id not in result.get("ids", []) or result["fehler"]:
            continue
        quelle = next(x for x in hit["hits"] if x["id"] == memory_id)
        digest = sha256(quelle["text"].encode()).hexdigest()
        if result.get("text_sha256", {}).get(memory_id) == digest:
            used.add(hit["receipt"])
            verified.append({"query": query, "utc": hit["utc"], "tool_call": call["id"],
                             "sek": call["sek"], "text_sha256": digest, "receipt": hit["receipt"]})
    return verified
