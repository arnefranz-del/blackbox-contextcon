"""Recover a completed BLACKBOX review and recheck a decision at its archived commit."""
import argparse
import base64
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from uuid import UUID, uuid4

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pruefstand.gate import LABEL_CASES, REPLAY_RUNS, SHIPPING_CASES, check, rule_record

RECORD = ROOT / "belege/phase2-release-record.json"
RECEIPT = ROOT / "belege/phase2-meko-abschluss.json"
AGENT = "codex-blackbox"


def distinct_conversations(writer, reader):
    try:
        return isinstance(writer, str) and isinstance(reader, str) and UUID(writer) != UUID(reader)
    except ValueError:
        return False


def utc_stamp(value):
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, TypeError, ValueError) as error:
        raise ValueError("Invalid round-trip UTC timestamp") from error
    if stamp.utcoffset() != timezone.utc.utcoffset(stamp):
        raise ValueError("Expected a UTC round-trip timestamp")
    return stamp


def field(response, *names):
    from meko import objects
    for part in objects(response):
        for name in names:
            if part.get(name):
                return part[name]
    raise ValueError("Meko response missing " + "/".join(names))


def conversation(client, title):
    return field(client.call("conversation_create", agent_id=AGENT, session_id=str(uuid4()),
                             title=title), "conversation_id", "id")


def full_pass(cases, expected):
    return set(cases) == set(expected) and all(bit is True for bit in cases.values())


def decision_record(audit):
    proof = audit["proof"]
    receipts = proof["receipts"]
    if (type(proof["matched"]) is not int or proof["matched"] != len(receipts)
            or type(proof["before_change"]) is not int or any(type(r["before_boundary"]) is not bool for r in receipts)
            or proof["before_change"] != (sum(r["before_boundary"] for r in receipts) if proof["changed_python_files"] else 0)
            or (audit["mode"] == "baseline" and receipts)):
        raise ValueError("Review decision has inconsistent source evidence")
    if set(audit["labels"]) != set(LABEL_CASES) or set(audit["shipping"]) != set(SHIPPING_CASES):
        raise ValueError("Review decision has missing or unexpected test cases")
    results = [c["ok"] for c in (*audit["labels"].values(), *audit["shipping"].values())]
    results.append(audit["workload"]["ok"])
    if any(type(bit) is not bool for bit in results):
        raise ValueError("Review decision has an invalid test result")
    decision = "BLOCK" if not all(results) else ("VERIFIED" if proof["before_change"] else "NO RECEIPT")
    if audit["decision"] != decision:
        raise ValueError("Review decision disagrees with its tests or source evidence")
    return {
        "run": audit["run"], "commit": audit["commit"], "decision": audit["decision"],
        "basis": audit["reason"], "mode": audit["mode"], "entry": audit["entry"],
        "receipts": proof["matched"], "before_change": proof["before_change"],
        "searches": [
            {"query": r["query"], "utc": r["utc"], "receipt": r["receipt"],
             "tool_call": r["tool_call"], "before_boundary": r["before_boundary"]}
            for r in proof["receipts"]
        ],
        "changed_python_files": proof["changed_python_files"],
        "label_pass": sum(t["ok"] for t in audit["labels"].values()),
        "shipping_pass": sum(t["ok"] for t in audit["shipping"].values()),
        "workload_pass": audit["workload"]["ok"],
    }


def verify_merge(bundle, merge, base, candidate):
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(["git", "clone", "--bare", "--quiet", str(bundle), tmp], check=True)
        def git(*args):
            return subprocess.check_output(["git", "-C", tmp, *args], text=True).strip()
        if (git("rev-parse", "refs/heads/main") != merge or
                git("show", "-s", "--format=%P", merge).split() != [base, candidate] or
                git("show", "-s", "--format=%T", merge) != git("show", "-s", "--format=%T", candidate)):
            raise ValueError("The archived merge does not contain the qualifying candidate's tree")


def summary_record():
    audits = json.loads((ROOT / "belege/phase2-ergebnis.json").read_text())
    job = json.loads((ROOT / "belege/phase2-integration.json").read_text())
    rule = rule_record(ROOT)
    names = [row["run"] for row in audits["runs"]]
    if (len(names) != len(REPLAY_RUNS) or set(names) != set(REPLAY_RUNS) or audits.get("error") or
            audits.get("pending_runs") or audits.get("missing_runs") or audits.get("status", "COMPLETE") != "COMPLETE"):
        raise ValueError("Finish the independent 14-run review before sealing this case file")
    decisions = [decision_record(a) for a in audits["runs"]]
    selected = job["selected"]
    eligible = next((name for name in ("p3m1","p3m2","p3m3","p2m1","p2m2","p2m3")
                     if any(x["run"]==name and x["decision"]=="VERIFIED" for x in audits["runs"])),None)
    if selected != eligible:
        raise ValueError("Integration does not match the recorded selection policy")
    if selected:
        candidate = next(a for a in audits["runs"] if a["run"]==selected)
        if (job["status"] != "verified_local_merge" or job["candidate_commit"] != candidate["commit"] or
                not full_pass(job["label_tests"], ("A1","A2")) or
                not full_pass(job["shipping_tests"], (f"B{i}" for i in range(1,6))) or job["workload"]["ok"] is not True):
            raise ValueError("Integration is not bound to the qualifying candidate")
        integrated_commit = job["merge_commit"]
        verify_merge(ROOT / "belege/phase2-integration.bundle", integrated_commit, rule["commit"], candidate["commit"])
    else:
        previous = json.loads((ROOT / "belege/integration.json").read_text())
        control = next(a for a in audits["runs"] if a["run"] == "c1")
        if (job["status"] != "retained_phase1_control" or job["current_demo_commit"] != previous["merge_commit"] or
                previous["herkunft"] != "c1" or control["decision"] != "NO RECEIPT"):
            raise ValueError("The retained integration must match the reviewed Phase 1 control")
        integrated_commit = job["current_demo_commit"]
        if job.get("merge_commit", integrated_commit) != integrated_commit:
            raise ValueError("The retained integration has conflicting commit identities")
        verify_merge(ROOT / "belege/lager.bundle", integrated_commit, rule["commit"], control["commit"])
    derived_record = ROOT / "belege/phase2-rettung.json"
    derived_bundle = ROOT / "belege/phase2-rettung.bundle"
    report_bytes = derived_record.read_bytes()
    report = json.loads(report_bytes)
    bundle = report["bundle"]
    recovery = {derived_record.name: sha256(report_bytes).hexdigest()}
    if bool(report["selected"]) != (bundle is not None) or (bundle is not None) != derived_bundle.is_file():
        raise ValueError("Recovery selection and bundle presence disagree")
    if bundle is not None:
        digest = sha256(derived_bundle.read_bytes()).hexdigest()
        if bundle["file"] != derived_bundle.name or bundle["sha256"] != digest:
            raise ValueError("Recovery bundle differs from the recorded digest")
        recovery[derived_bundle.name] = digest
    return {"format":"blackbox-review-v1", "source_id":rule["source_id"], "source_memory":rule["memory_id"],
            "source_text_sha256":sha256(rule["text"].encode()).hexdigest(),
            "selected":selected, "integration":job["status"],
            "integrated_commit":integrated_commit,
            "format_recovery_sha256":recovery,
            "decisions":decisions}


def recover(content_hash, *, with_receipt=False):
    from meko import Meko
    with Meko() as client:
        conv = conversation(client, "BLACKBOX · recover private case file")
        response = client.call("artifact_get", agent_id=AGENT, conversation_id=conv, content_hash=content_hash)
    data = base64.b64decode(field(response, "content_base64"), validate=True)
    if sha256(data).hexdigest() != content_hash:
        raise ValueError("Recovered artifact differs from the committed review")
    if with_receipt:
        return data, {"conversation_id":conv, "utc":datetime.now(timezone.utc).isoformat()}
    return data


def seal():
    from meko import Meko
    data = (json.dumps(summary_record(),ensure_ascii=False,sort_keys=True,indent=2)+"\n").encode()
    digest = sha256(data).hexdigest()
    with Meko() as client:
        conv = conversation(client, "BLACKBOX · store final private case file")
        response = client.call("artifact_put", agent_id=AGENT, conversation_id=conv,
                               filename="blackbox-review.json",content_type="application/json",
                               content_base64=base64.b64encode(data).decode("ascii"))
    stored_utc = datetime.now(timezone.utc).isoformat()
    acknowledged = field(response,"content_hash","sha256","hash")
    fetched, readback = recover(digest, with_receipt=True)
    if acknowledged != digest or fetched != data or not distinct_conversations(conv, readback["conversation_id"]):
        raise ValueError("Meko has not confirmed a byte-identical round trip")
    RECORD.write_bytes(data)
    RECEIPT.write_text(json.dumps({"service":"Meko Cloud","stored":"artifact_put","recovered":"artifact_get",
                                    "fresh_read_conversation":True,"content_hash":digest,"bytes":len(data),
                                    "write":{"conversation_id":conv,"utc":stored_utc,"acknowledged_hash":acknowledged},
                                    "read":readback,
                                    "file":RECORD.name},indent=2)+"\n")
    print("Stored and recovered a byte-identical review artifact in separate Meko conversations:",digest)


def resume(live, name):
    receipt = json.loads(RECEIPT.read_text())
    archive = RECORD.read_bytes()
    digest = sha256(archive).hexdigest()
    write, read = receipt["write"], receipt["read"]
    keys = {"service":"Meko Cloud", "stored":"artifact_put", "recovered":"artifact_get",
            "file":RECORD.name, "content_hash":digest}
    if (any(receipt.get(k) != v for k, v in keys.items()) or receipt.get("fresh_read_conversation") is not True
            or type(receipt.get("bytes")) is not int or receipt["bytes"] != len(archive)
            or write.get("acknowledged_hash") != digest or
            not distinct_conversations(write.get("conversation_id"), read.get("conversation_id"))):
        raise ValueError("Archived round-trip receipt disagrees with the artifact or conversation identities")
    stamps = [utc_stamp(r.get("utc")) for r in (write, read)]
    if stamps[1] < stamps[0]:
        raise ValueError("Archived round-trip times are inconsistent")
    data = recover(digest) if live else archive
    if data != archive:
        raise ValueError("Review record checksum mismatch")
    record = summary_record()
    expected = (json.dumps(record,ensure_ascii=False,sort_keys=True,indent=2)+"\n").encode()
    if data != expected:
        raise ValueError("Recovered review differs from local source, integration or decision records")
    rows = {r["run"]:r for r in record["decisions"]}
    selected = name.lower() if name else record["selected"] or "r1"
    if selected not in rows:
        raise ValueError("Run absent from recovered case file")
    observed = check(ROOT, selected)
    row = rows[selected]
    if decision_record(observed) != row:
        raise ValueError("Replayed evidence disagrees with the recovered record")
    print(f"{'Meko Cloud' if live else 'Archived artifact'} · {len(rows)} decisions · SHA-256 {digest}")
    print(f"Resumed {selected.upper()} at {row['commit']} · {row['decision']}")


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    cmds=parser.add_subparsers(dest="cmd",required=True)
    cmds.add_parser("seal-private",help="store the final compact review in the configured private Meko datapack")
    sub=cmds.add_parser("resume",help="verify the record and rerun one archived candidate")
    sub.add_argument("run",nargs="?")
    sub.add_argument("--live",action="store_true",help="fetch the exact review from the configured Meko account")
    args=parser.parse_args()
    if args.cmd=="seal-private":
        seal()
    else:
        resume(args.live,args.run)
