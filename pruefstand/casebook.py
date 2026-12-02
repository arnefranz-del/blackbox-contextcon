"""Six independent case dimensions derived from the portable evidence and freshly run checks."""
import ast
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile

from . import gate
from .dateivorschlag import proposal_text
from .recover_proposal import decode

VERSION = "blackbox-casebook-v1"
GOAL = "Ship a replacement. A retry should return the first booking. A second intended shipment on the same order needs its own booking."
LIMIT = "The receipt records delivery of text. It cannot establish understanding, correct use or a performance advantage."
HISTORIC_LIMIT = "The historical record contains the task, final answer and selected client events. A complete verbatim conversation was not archived."


def digest(data):
    return hashlib.sha256(data).hexdigest()


def grade(results):
    return f"{sum(x['ok'] is True for x in results.values())}/{len(results)}"


def functions(source):
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return {}
    return {n.name: ast.dump(n, include_attributes=False) for n in tree.body
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}


def revision(bundle, base, commit):
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp)/"tree"
        gate.git("clone", "--bare", "--quiet", bundle, repo)
        git = ["git", "-C", str(repo)]
        patch = subprocess.check_output([*git, "-c", "diff.indentHeuristic=false", "diff", "--diff-algorithm=myers", "--full-index",
                                         "--no-color", "--no-ext-diff", "--no-textconv", "--no-renames",
                                         "--src-prefix=a/", "--dst-prefix=b/", "-U2", base, commit, "--"])
        def product(at):
            files = gate.git("ls-tree", "--name-only", at, cwd=repo).splitlines()
            return functions(gate.git("show", at + ":lager.py", cwd=repo)) if "lager.py" in files else {}
        before, after = product(base), product(commit)
        return {"base": base, "commit": commit, "tree": gate.git("rev-parse", commit+"^{tree}", cwd=repo),
                "diff": patch.decode("utf-8"), "diff_sha256": digest(patch),
                "changed_existing_functions": sorted(k for k in before if before[k] != after.get(k)),
                "added_functions": sorted(after.keys() - before.keys())}


def diagnosis(row, rev, error, secondary, meta):
    shipping = row["shipping"]
    if secondary.get("status") == "recovered_verified" and secondary.get("candidate", {}).get("ok") is True:
        return ("format_rejection", "The patch reader rejected a working answer",
                f"The original checkout passed {grade(shipping)} shipping tests. The same file operation, replayed on the recorded base, passed {grade(secondary['candidate']['shipping'])}.",
                "recover", "Recover and test the recorded patch.")
    if row["decision"] == "BLOCK":
        if ("versandlabel" in rev["changed_existing_functions"] and row["entry"].endswith(":versandlabel")
                and not row["labels"]["A1"]["ok"] and not shipping["B1"]["ok"] and error):
            return ("wrong_function", "The agent changed label printing instead of shipping",
                    f"The Git diff changes versandlabel. The shipping test called that entry and reported: {error}",
                    "repair", "Repair the shipping code and restore label printing.")
        if meta.get("patch_applied") is False and not rev["diff"]:
            return ("no_applied_change", "No change reached the shipping checkout",
                    "The original application failed and the Git diff against the starting commit is empty.",
                    "inspect_answer", "Inspect the recorded answer and parser result before requesting another patch.")
        return ("failed_behavior", "The changed code failed the shipping review",
                error or f"The independent shipping suite passed {grade(shipping)} tests.",
                "repair", "Repair the failed behavior and rerun the shipping checks.")
    return ("working_code", "The shipping checkout passed its tests",
            f"Labels {grade(row['labels'])}, shipping {grade(shipping)}, carrier bookings {row['workload']['actual_bookings']} of {row['workload']['expected_bookings']}.",
            "retain", "Keep the tested implementation and record its observed context.")


def unavailable(name, dataset, status, reason):
    return {"id":name, "dataset":dataset, "goal":None, "diagnosis":{"kind":"unknown", "title":"Evidence unavailable", "basis":reason},
            "original":{"status":"unknown"}, "evidence":{"status":status, "detail":reason},
            "context":{"status":"unknown"}, "recovery":{"status":"unverified"},
            "action":{"code":"obtain_evidence", "text":"Obtain the missing or consistent records and repeat the review."},
            "uncertainty":[reason], "details":{}, "command":"python3 -B blackbox.py cases "+name}


def test_observations(record):
    result = {}
    for key, check in record["tests"].items():
        output = check.get("unittest", "")
        # Original stderr can contain local paths. Preserve the recorded terminal result and exceptions.
        result[key] = [line.strip() for line in output.splitlines()
                       if line.startswith(("TypeError:", "AttributeError:", "AssertionError:", "ImportError:",
                                           "NameError:", "RuntimeError:", "FAILED (", "OK", "Ran 1 test"))]
    return result


def historical(root, row, secondary, rule):
    name = row["run"]
    if row["decision"] == "INVALID":
        return unavailable(name,"historical","inconsistent",row["reason"])
    path = root/"belege/vergleich"/name
    meta = gate.json_object(path/"lauf.json")
    audit = gate.json_object(path/"abnahme.json")
    gate.require(meta["commit"] == row["commit"] == audit["commit"] and meta["lauf"] == name,
                 "The case details and checked Git revision differ.")
    rev = revision(path/"stand.bundle", meta.get("checkout_commit", meta["start_commit"]), row["commit"])
    result = meta.get("result") or {}
    answer = result.get("result") or ""
    events = gate.logs(path/"client.jsonl")
    applies = [e for e in events if e.get("typ") == "apply"]
    parser = {k:applies[0][k] for k in ("ok","sha256","error","tree") if k in applies[0]} if applies else None
    observed = test_observations(audit)
    error = next((s for s in observed["B1"] if "Error:" in s), "")
    secondary = secondary or {}
    category, title, basis, choice, instruction = diagnosis(row,rev,error,secondary,meta)
    relative = "belege/vergleich/"+name+"/"
    files = [relative+"lauf.json",relative+"client.jsonl",relative+"stand.bundle",relative+"abnahme.json"]
    if (path/"meko.jsonl").is_file():
        files.append(relative+"meko.jsonl")
    proof = row["proof"]
    hits = proof["receipts"]
    prior = sum(r["before_boundary"] for r in hits)
    context = {"status":"received_before_boundary" if prior else ("received" if hits else "no_matching_receipt"),
               "matched":len(hits), "before_boundary":prior, "boundary":proof["boundary_kind"],
               "delivered_rule":rule["text"] if hits else None, "source":rule["source_id"] if hits else None,
               "text_sha256":proof["original_sha256"] if hits else None, "receipts":hits}
    operations = []
    if parser and parser["ok"]:
        operations = json.loads(proposal_text(answer))["changes"]
    recovery = {"status":secondary.get("status","outside_secondary_study"), "observations":secondary}
    handoff = secondary.get("handoff")
    if handoff:
        context["events"] = {k:handoff[k] for k in ("tool_event","result_event","proposal_event","primary_apply_event")}
    if secondary.get("candidate"):
        files.append("belege/phase2-rettung.json")
        parsed = decode(answer)
        gate.require(parsed and secondary["answer_sha256"] == digest(answer.encode()) and
                     secondary["array_sha256"] == digest(parsed[0].encode()), "Recovered operations disagree with the original answer.")
        operations = parsed[1]
        if secondary.get("merge"):
            bundle = root/"belege/phase2-rettung.bundle"
            files.append("belege/"+bundle.name)
            recovery["revision"] = revision(bundle, rev["base"], secondary["candidate"]["commit"])
    tests = {"labels":row["labels"], "shipping":row["shipping"], "workload":row["workload"]}
    runtime = None
    for filename in ("modell.json", "modell-nacharbeit.json"):
        source = root/"belege/vergleich"/filename
        if source.is_file():
            model_record = gate.json_object(source)
            if meta.get("gguf") == "sha256-" + model_record["sha256"]:
                runtime = model_record.get("runtime_release") or model_record.get("laufzeit")
                files.append("belege/vergleich/"+filename)
                break
    return {"id":name, "dataset":"historical", "goal":GOAL,
            "diagnosis":{"kind":category,"title":title,"basis":basis},
            "original":{"status":"failed" if row["decision"]=="BLOCK" else "passed", "verdict":row["decision"], **tests},
            "evidence":{"status":"consistent", "detail":"The archived checkout, available records and independent test outcomes agree.",
                        "files":files}, "context":context, "recovery":recovery,
            "action":{"code":choice, "text":instruction}, "uncertainty":[HISTORIC_LIMIT, LIMIT],
            "details":{"client":meta.get("client"), "model":meta.get("modell"), "recorded_at":meta.get("utc"),
                       "model_weights":meta.get("gguf"), "runtime_record":runtime, "seed":meta.get("seed"),
                       "task":meta.get("prompt"), "answer":answer or None, "answer_sha256":digest(answer.encode()) if answer else None,
                       "parser":parser, "operations":operations, "revision":rev, "test_output":observed,
                       "entry":row["entry"], "hash_scope":"Matching hashes establish content consistency. The archive records the claimed origin."},
            "command":"python3 -B blackbox.py cases "+name}


def build(root, report, secondary_rows):
    raw = {r["run"]:r for r in report["runs"]}
    derived = {r["run"]:r for r in secondary_rows}
    rule = gate.rule_record(root) if any(r["decision"] != "INVALID" for r in raw.values()) else None
    cases = []
    for name in gate.REPLAY_RUNS:
        if name in raw:
            case = historical(root,raw[name],derived.get(name),rule)
            if name in gate.COMPARISON_RUNS and name not in derived:
                case["recovery"] = {"status":"unverified"}
                case["uncertainty"].append("A complete, consistent secondary review was unavailable for this replay.")
        else:
            reason = "This historical run has no completed snapshot."
            case = unavailable(name,"historical","missing",reason)
        cases.append(case)
    datasets = {"historical":{"status":report["status"], "expected_cases":list(gate.REPLAY_RUNS),
                              "missing_cases":report["missing_runs"], "pending_cases":report["pending_runs"],
                              "distinct_result_trees":len({c["details"]["revision"]["tree"] for c in cases if c["details"].get("revision")})}}
    newer = new_series(root)
    datasets["casefiles-v1"] = {k:v for k,v in newer.items() if k!="cases"}
    cases.extend(newer["cases"])
    featured = {code:next((c["id"] for c in cases if c["diagnosis"]["kind"] == kind),None)
                for code,kind in (("repair","wrong_function"),("recover","format_rejection"))}
    states = {dataset["status"] for dataset in datasets.values()}
    status = "INVALID" if "INVALID" in states else ("COMPLETE" if states == {"COMPLETE"} else "INCOMPLETE")
    return {"version":VERSION, "status":status, "datasets":datasets, "cases":cases, "featured":featured}


def new_series(root):
    if not (root/"neue_akten/manifest.json").is_file():
        return {"status":"UNAVAILABLE", "cases":[], "errors":["The separate case manifest is absent."]}
    try:
        from .aktenserie_nachweis import scan
        from .akten_wiederaufnehmen import INDEX, RESULT, verified_summary
    except ImportError:
        return {"status":"INVALID", "cases":[], "errors":["The separate evidence verifier is unavailable."]}
    try:
        batch = scan(root)
    except (OSError, KeyError, IndexError, AttributeError, TypeError, ValueError, subprocess.SubprocessError) as exc:
        return {"status":"INVALID", "cases":[], "errors":[f"The separate manifest could not be verified ({type(exc).__name__})."]}
    missing_closure = [name for name in (INDEX, RESULT) if not (root/"neue_akten"/name).is_file()]
    if not (missing_closure or batch["missing_cases"] or batch["errors"]):
        try:
            verified_summary(root)
        except (OSError, KeyError, IndexError, AttributeError, TypeError, ValueError, subprocess.SubprocessError) as exc:
            batch["errors"].append(f"Closing records: {exc}")
    cases = []
    for row in batch["cases"]:
        try:
            cases.append(adapt_series(root, row))
        except (OSError, KeyError, TypeError, ValueError) as exc:
            batch["errors"].append(f"{row['id']}: cannot bind case evidence ({type(exc).__name__}).")
    ids = [c["id"] for c in cases]
    gate.require(len(set(ids)) == len(ids) and set(ids).isdisjoint(gate.REPLAY_RUNS),
                 "The separate dataset contains duplicate or historical case names.")
    status = "INVALID" if batch["errors"] else ("INCOMPLETE" if batch["missing_cases"] or missing_closure else "COMPLETE")
    for name in batch["expected_cases"]:
        if name not in ids:
            missing = name in batch["missing_cases"]
            cases.append(unavailable(name, batch["dataset"], "missing" if missing else "inconsistent",
                                     "The separate recorded case is missing." if missing else "The separate case failed evidence verification."))
    return {"status":status, "dataset":batch["dataset"], "expected_cases":batch["expected_cases"],
            "missing_cases":batch["missing_cases"], "missing_closing_records":missing_closure,
            "errors":batch["errors"], "reviewed_cases":len(ids),
            "recorded_agent_decisions":sum(len(c["details"].get("decisions", [])) for c in cases), "cases":cases}


def adapt_series(root, row):
    files = row["files"]
    def read(name):
        return (root/files[name]).read_bytes()
    meta = json.loads(read("meta.json"))
    transcript = json.loads(read("trace.json"))
    answer = read("original-answer.txt")
    primary = row["original"]
    rec = dict(row["recovery"])
    base = gate.json_object(root/"neue_akten/manifest.json")
    revision = {"base":base["base"], "commit":None,
                "tree":primary["tree"], "diff":read("original.diff").decode(), "diff_sha256":primary["diff_sha256"]}
    context = dict(row["context"])
    search = next(e for e in transcript if e.get("name") == "memory_search")
    context.update(query=search["args"]["query"], returned=json.loads(search["return_text"]),
                   event=search["seq"], detail="The recorded search result reached the author before its answer.")
    context["author_event"] = next(e["seq"] for e in transcript if e.get("stage") == "author")
    if "recovery.diff" in files:
        rec["revision"] = {"tree":rec["tree"], "diff_sha256":rec["diff_sha256"], "diff":read("recovery.diff").decode()}
    failed = [name for name,t in primary["tests"].items() if not t["ok"]]
    if row["evidence"].get("reviewer_copy", "").startswith("controlled omission"):
        kind,title,basis = ("incomplete_review_copy","The review copy omitted evidence",
                            "The reviewer's handoff lacked the diff and the chosen probe result. The complete study archive records this controlled omission.")
        action, instruction = "request_evidence", "Request the missing diff and probe result before deciding."
    elif not primary["parser"]["accepted"] and rec["status"] == "passed":
        kind,title,basis = ("controlled_format_rejection","The controlled transport envelope blocked a working proposal",
                            "The original parser rejected the delivered envelope. Decoding the same answer on the original base passed the separately rerun probes.")
        action, instruction = "recover", "Recover the recorded source on the frozen base and verify the new tree."
    elif not primary["parser"]["accepted"]:
        kind,title,basis = ("no_applied_change","The original parser declined the answer",primary["parser"]["reason"])
        action, instruction = "inspect_answer", "Review the original answer before requesting an implementation."
    elif failed:
        kind,title,basis = ("failed_behavior","The original checkout failed its probes","Failed probes: "+", ".join(failed)+".")
        action, instruction = "repair", "Repair the behavior shown by the failed probes."
    else:
        kind,title,basis = ("working_code","The original checkout passed its probes","The recorded journal and returned receipts matched across "+str(len(primary["tests"]))+" probes.")
        action, instruction = "retain", "Retain the tested checkout and record the limits of the probes."
    sessions = meta["sessions"]
    author = sessions.get("author", {})
    decision = next((d for d in row["decisions"] if d["stage"]=="disposition"), {})
    expected_choice = {"recover":"restore","repair":"repair","retain":"accept","request_evidence":"request_evidence",
                       "inspect_answer":"request_evidence"}[action]
    alignment = "agrees" if expected_choice == row["next_action"] else "disagrees"
    return {"id":row["id"], "dataset":"casefiles-v1", "goal":row["task"],
            "diagnosis":{"kind":kind, "title":title, "basis":basis},
            "original":primary, "evidence":dict(row["evidence"],files=list(files.values())), "context":context, "recovery":rec,
            "action":{"code":action, "text":instruction, "recorded_reviewer_choice":row["next_action"],
                      "recorded_reviewer_reason":decision.get("reason"), "reviewer_alignment":alignment},
            "uncertainty":row["uncertainty"] if isinstance(row["uncertainty"], list) else [row["uncertainty"]],
            "details":{"split":row["split"], "condition":row["condition"], "decisions":row["decisions"], "files":files,
                       "client":author.get("client") or meta.get("client"), "model":author.get("model"), "sessions":sessions,
                       "recorded_at":meta.get("started_utc"),
                       "task":row["task"], "answer":answer.decode(), "answer_sha256":digest(answer),
                       "parser":primary["parser"], "operations":json.loads(answer), "revision":revision, "test_output":primary["tests"]},
            "command":"python3 -B blackbox.py cases "+row["id"]}
