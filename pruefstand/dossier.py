"""Render the shared, freshly replayed case model as a self-contained offline HTML file."""
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = Path(__file__).with_name("dossier.html")
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import blackbox


def render(recorded, faults, output):
    replay = blackbox.replay(ROOT)
    if replay.get("historical_status",replay["status"]) != "COMPLETE":
        raise ValueError(replay.get("error") or "Incomplete historical evidence")
    newer = replay["casebook"]["datasets"]["casefiles-v1"]
    if newer["status"] not in {"COMPLETE", "UNAVAILABLE"}:
        raise ValueError("The four-case study cannot be verified for this export")
    if recorded.get("error") or recorded.get("pending_runs") or recorded.get("missing_runs"):
        raise ValueError("The supplied historical review is incomplete")
    if len(recorded["runs"]) != len(replay["runs"]) or recorded["incident"] != replay["incident"]:
        raise ValueError("The recorded and replayed historical evidence disagree")
    for fresh, saved in zip(replay["runs"], recorded["runs"]):
        if any(json.dumps(v, sort_keys=True) != json.dumps(saved[k], sort_keys=True) for k,v in fresh.items()):
            raise ValueError("The recorded decision disagrees with the fresh checkout")
    book = replay["casebook"]
    template = TEMPLATE.read_text(encoding="utf-8")
    reader_id = book["featured"]["recover"]
    reader = next((c for c in book["cases"] if c["id"] == reader_id), None)
    version_material = json.dumps(reader, sort_keys=True, ensure_ascii=False).encode() + template.encode()
    reader_version = hashlib.sha256(version_material).hexdigest()[:16]
    contrast = json.loads((ROOT/"belege/gegenprobe-journal.json").read_bytes())
    by_id = {r["run"]:r["commit"] for r in replay["runs"]}
    if {k:r["commit"] for k,r in contrast["runs"].items()} != by_id:
        raise ValueError("The carrier comparison refers to different checkouts")
    handoffs = {}
    for case in book["cases"]:
        if case["dataset"] != "casefiles-v1" or not case["details"].get("files"):
            continue
        receipt_path = case["details"]["files"]["artifact-read.json"]
        content = (ROOT / receipt_path).read_bytes()
        digest = hashlib.sha256(content).hexdigest()
        if digest != case["context"]["artifact_sha256"]:
            raise ValueError("The embedded handoff differs from the reviewed receipt")
        handoffs[case["id"]] = {"path":receipt_path, "sha256":digest, "text":content.decode("utf-8")}
    declared_kinds = {}
    if newer["status"] == "COMPLETE":
        manifest = json.loads((ROOT / "neue_akten/manifest.json").read_bytes())
        declared_kinds = {case["id"]: case["kind"] for case in manifest["cases"]}
    data = {"casebook":book, "incident":replay["incident"], "reader":{"case":reader_id,"version":reader_version},
            "declaredKinds":declared_kinds,
            "handoffs":handoffs,
            "contrast":{"count_pass":contrast["phase2_count_pass"],"wrong_kind_or_order":contrast["wrong_shipping_kind_or_order"]},
            "faults":[{"name":r["case"],"seven":r["seven_pass"],"load":r["carrier_workload"]["ok"]} for r in faults["cases"]]}
    payload = json.dumps(data,ensure_ascii=False,separators=(",",":")).replace("<","\\u003c")
    output.write_text(template.replace("__CASE_JSON__",payload),encoding="utf-8")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("Usage: python3 -B pruefstand/dossier.py belege/phase2-ergebnis.json BLACKBOX.html")
    render(json.loads(Path(sys.argv[1]).read_bytes()),
           json.loads((ROOT/"belege/phase2-fehlerproben.json").read_bytes()), Path(sys.argv[2]))
