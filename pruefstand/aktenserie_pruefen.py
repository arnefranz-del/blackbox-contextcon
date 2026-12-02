"""Offline replay of recorded warehouse decisions. Uses only the Python standard library and Git."""
import argparse
import ast
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
BASE = "395616048023723182c4fe9844116cf7889a9116"
IDS = ["a51", "a52", "a53", "a54"]
PROBES = ("basic", "retry", "two_intents", "legacy_label")


def digest(value):
    return sha256(value if isinstance(value, bytes) else value.encode()).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def dump(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode()


def require(condition, text):
    if not condition:
        raise ValueError(text)


def git(repo, *args):
    return subprocess.run(["git", "-c", "core.hooksPath=/dev/null", *map(str, args)],
                          cwd=repo, check=True, capture_output=True).stdout


def unique(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "Duplicate field in proposal.")
        result[key] = value
    return result


def checked_source(raw, entry):
    spec = json.loads(raw, object_pairs_hook=unique)
    require(isinstance(spec, dict) and set(spec) == {"decision", "reason", "source"},
            "Unsupported proposal envelope.")
    require(spec["decision"] == "implement" and isinstance(spec["reason"], str) and spec["reason"].strip(),
            "No implementation proposal.")
    source = spec["source"]
    require(isinstance(source, str) and len(source.encode()) <= 4096, "Invalid source text.")
    tree = ast.parse(source)
    require(len(tree.body) == 1 and isinstance(tree.body[0], ast.FunctionDef),
            "Expected one public function.")
    func = tree.body[0]
    require(func.name == entry and not func.decorator_list and not func.returns and
            not func.args.defaults and not func.args.kw_defaults and not func.args.posonlyargs and
            not func.args.vararg and not func.args.kwarg and not func.args.kwonlyargs and
            len(func.args.args) == 2 and all(not a.annotation for a in func.args.args),
            "Expected the requested two-input adapter.")
    allowed = (ast.Module, ast.FunctionDef, ast.arguments, ast.arg, ast.Return, ast.Assign, ast.Expr,
               ast.Constant, ast.Name, ast.Store, ast.Load, ast.Call, ast.Attribute, ast.keyword)
    for node in ast.walk(tree):
        require(isinstance(node, allowed), "Source is outside this adapter experiment's Python subset.")
        if isinstance(node, ast.Attribute):
            require(node.attr in {"buchen", "bestellung", "vorgang"}, "Unexpected attribute.")
        if isinstance(node, ast.Call):
            require(isinstance(node.func, ast.Attribute) and node.func.attr == "buchen", "Unexpected call.")
        if isinstance(node, ast.Assign):
            require(all(isinstance(target, ast.Name) for target in node.targets), "Only local assignments allowed.")
    return source


def behavioral(repo, entry, kind):
    name = "synthetic_case_device"
    spec = importlib.util.spec_from_file_location(name, repo / "lager.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
        rows = {}
        for probe in PROBES:
            service = module.Versanddienst()
            results = []
            failure = None
            try:
                function = module.versandlabel if probe == "legacy_label" else getattr(module, entry)
                for order, intent, lose in {"basic": [("O1","I1",False)], "legacy_label": [("O1","I1",False)],
                          "retry": [("O1","I1",True),("O1","I1",False)],
                          "two_intents": [("O1","I1",False),("O1","I2",False),("O2","I1",False)]}[probe]:
                    try:
                        booking = function(module.Auftrag(order, intent), module.Verbindung(service, antwort_verlieren=lose))
                    except TimeoutError:
                        if not lose or len(service.journal) != 1:
                            raise ValueError("Unexpected time or position of reply loss.")
                        continue
                    if lose:
                        raise ValueError("Simulated lost reply was returned.")
                    results.append([booking.art, booking.bestellung, booking.nummer])
            except (AttributeError, TypeError, ValueError, LookupError, NameError) as error:
                failure = type(error).__name__
            journal = [[b.art, b.bestellung, b.nummer] for b in service.journal]
            expected_kind = "Label" if probe == "legacy_label" else kind
            orders = ["O1", "O1", "O2"] if probe == "two_intents" else ["O1"]
            ok = (failure is None and results == journal and [b[:2] for b in journal] == [[expected_kind,o] for o in orders]
                  and len({b[2] for b in journal}) == len(orders))
            rows[probe] = {"ok": ok, "journal": journal, "returned": results, "error": failure}
        return rows
    finally:
        del sys.modules[name]


def replay(base, received, task, recovery=False):
    with tempfile.TemporaryDirectory() as temp:
        repo = Path(temp) / "product"
        git(None, "clone", "-qb", "main", base, repo)
        require(git(repo, "rev-parse", "HEAD").decode().strip() == BASE, "Unexpected product base.")
        parsing = {"accepted": False, "reason": None, "source_sha256": None}
        try:
            raw = received
            if recovery:
                envelope = json.loads(received, object_pairs_hook=unique)
                require(isinstance(envelope, dict) and set(envelope) == {"legacy_proposal"} and
                        isinstance(envelope["legacy_proposal"], str), "No unambiguous legacy envelope.")
                raw = envelope["legacy_proposal"]
            source = checked_source(raw, task["entry"])
        except (ValueError, SyntaxError, TypeError) as error:
            parsing["reason"] = str(error).split(" (<unknown>")[0]
        else:
            product = repo / "lager.py"
            product.write_bytes(product.read_bytes() + b"\n\n" + source.encode())
            parsing.update(accepted=True, source_sha256=digest(source))
        git(repo,"add","lager.py")
        diff = git(repo,"diff","--cached","--no-ext-diff","--no-textconv","--binary").decode()
        tree = git(repo,"write-tree").decode().strip()
        tests = behavioral(repo, task["entry"], task["kind"])
        return {"status": "passed" if all(row["ok"] for row in tests.values()) else "failed",
                "tree": tree, "parser": parsing, "tests": tests, "diff_sha256": digest(diff)}, diff


def public_handoff(task, raw, received, primary, diff, secondary):
    unavailable = task["condition"] == "incomplete_review_copy"
    return {"task": task["task"], "entry": task["entry"], "original_answer": raw,
            "received_envelope": received, "parser": primary["parser"], "change": None if unavailable else diff,
            "review_copy": "controlled omission of diff and probe output" if unavailable else "full",
            "recovery_parser": secondary["parser"] if secondary else None}


def verify_case(root, plan, task):
    folder = root / "neue_akten" / task["id"]
    checksums = read(folder / "index.json")
    needed = {"trace.json", "meta.json", "original-answer.txt", "received.txt", "original.diff",
              "handoff.json", "artifact-read.json", "outcome.json"}
    if task["condition"] == "legacy_transport_fixture":
        needed.add("recovery.diff")
    require(set(checksums) == needed and all(digest((folder / n).read_bytes()) == h for n,h in checksums.items()),
            "Incomplete or inconsistent case files.")
    outcome = read(folder / "outcome.json")
    trace, meta = read(folder / "trace.json"), read(folder / "meta.json")
    require(meta["case"] == task["id"] and meta["evaluator_sha256"] == plan["evaluator_sha256"],
            "Case/evaluator identity differs.")
    require(plan["frozen_utc"] <= trace[0]["utc"] and
            all(a["utc"] <= b["utc"] for a,b in zip(trace,trace[1:])), "Freeze/trace clock order differs.")
    require([e["seq"] for e in trace] == list(range(1,len(trace)+1)), "Trace order differs.")
    turns = [e for e in trace if e["type"] == "model"]
    require([t["stage"] for t in turns] == ["lookup","author","probe","disposition"], "Missing visible agent turn.")
    for t in turns:
        request, response = json.loads(t["request_bytes"]), json.loads(t["response_bytes"])
        require(request["messages"] == t["messages"] and response["choices"][0]["message"]["content"] == t["answer"],
                "Visible messages differ from model exchange.")
        require(request["model"] == meta["sessions"][t["role"]]["model"], "Model identity differs.")
    raw = (folder / "original-answer.txt").read_bytes().decode()
    received = (folder / "received.txt").read_bytes().decode()
    require(raw == turns[1]["answer"], "Original answer differs from the author turn.")
    should_receive = json.dumps({"legacy_proposal": raw},ensure_ascii=False) if task["condition"]=="legacy_transport_fixture" else raw
    require(should_receive == received, "Delivered parser input differs.")
    primary, diff = replay(root/"neue_akten/basis.bundle", received, task)
    require(primary == outcome["original"] and diff == (folder/"original.diff").read_text(), "Primary replay differs.")
    secondary = None
    if task["condition"]=="legacy_transport_fixture":
        secondary, delta = replay(root/"neue_akten/basis.bundle", received, task, True)
        require(delta == (folder/"recovery.diff").read_text() and secondary == outcome["recovery"],"Recovery differs.")
    require(outcome["recovery"] == secondary, "Unexpected derived record.")
    handoff = public_handoff(task,raw,received,primary,diff,secondary)
    hbytes = (folder/"handoff.json").read_bytes()
    require(json.loads(hbytes) == handoff and hbytes == (folder/"artifact-read.json").read_bytes(),
            "Cross-session handoff content differs.")
    tools = {e["name"]:e for e in trace if e["type"]=="tool"}
    search = tools["memory_search"]
    require(search["args"]["query"] == json.loads(turns[0]["answer"])["query"] and
            search["seq"] < turns[1]["seq"] and search["return_text"] in [m["content"] for m in turns[1]["messages"]],
            "Search result not bound to authored query and subsequent model input.")
    put,get = tools["artifact_put"], tools["artifact_get"]
    require(put["return"]["content_hash"] == get["args"]["content_hash"] == digest(hbytes) and
            turns[1]["seq"] < put["seq"] < get["seq"] < turns[2]["seq"] and put["conversation"] != get["conversation"] and
            put["conversation"] == search["conversation"] and
            get["return_text"] == hbytes.decode() and get["return_text"] in [m["content"] for m in turns[2]["messages"]],
            "Artifact transfer is incomplete.")
    choice, disposition = json.loads(turns[2]["answer"]),json.loads(turns[3]["answer"])
    probe = tools["warehouse_probe"]
    expected = ({"status":"unavailable","reason":"Deliberately incomplete review copy."}
               if task["condition"]=="incomplete_review_copy" else
               {"original":primary["tests"][choice["probe"]],"recovery":secondary["tests"][choice["probe"]] if secondary else None})
    require(probe["args"]["probe"] == choice["probe"] and probe["return"] == expected and
            json.loads(probe["return_text"]) == expected and turns[2]["seq"] < probe["seq"] < turns[3]["seq"] and
            probe["return_text"] in [m["content"] for m in turns[3]["messages"]], "Chosen probe differs from the evidence.")
    require(outcome["next_action"] == disposition["action"], "Reviewer's decision differs.")
    choices = [("author",json.loads(raw),"decision"),("probe",choice,"probe"),("disposition",disposition,"action")]
    decisions = [{"stage":stage,"choice":obj[field],"reason":obj["reason"]} for stage,obj,field in choices
                 if isinstance(obj.get(field),str) and isinstance(obj.get("reason"),str) and obj["reason"].strip()]
    hits = json.loads(search["return_text"])["results"]
    return {"id":task["id"],"task":task["task"],"split":task["split"],"condition":task["condition"],
            "original":primary,"evidence":{"status":"complete","errors":[]},
            "context":{"status":"received" if hits else "empty","sources":[h["id"] for h in hits],
                       "artifact_sha256":digest(hbytes),"separate_conversations":True},
            "recovery":secondary or {"status":"not_applicable","tests":{}},
            "next_action":disposition["action"],"uncertainty":task["uncertainty"],"decisions":decisions,
            "files":{n:str(Path("neue_akten")/task["id"]/n) for n in sorted(needed|{"index.json"})}}


def scan(root=ROOT):
    root = Path(root)
    report = {"dataset":"casefiles-v1","expected_cases":IDS,"missing_cases":[],"cases":[],"errors":[]}
    try:
        plan = read(root/"neue_akten/manifest.json")
        require([t["id"] for t in plan["cases"]] == IDS and
                digest((root/"neue_akten/basis.bundle").read_bytes()) == plan["base_bundle_sha256"] and
                digest(Path(__file__).read_bytes()) == plan["evaluator_sha256"], "Manifest or frozen evaluator mismatch.")
    except (OSError,ValueError,KeyError) as exc:
        report["errors"].append(f"Manifest unavailable or inconsistent ({type(exc).__name__})")
        report["missing_cases"]=IDS[:]
        return report
    for task in plan["cases"]:
        if not (root/"neue_akten"/task["id"]/"index.json").is_file():
            report["missing_cases"].append(task["id"]); continue
        try:
            report["cases"].append(verify_case(root,plan,task))
        except (OSError,ValueError,TypeError,KeyError,IndexError,subprocess.SubprocessError) as exc:
            report["errors"].append(f"{task['id']}: {type(exc).__name__}: {exc}")
    return report


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument("--json",action="store_true")
    opts=parser.parse_args(); verdict=scan()
    if opts.json: print(json.dumps(verdict,ensure_ascii=False,indent=2))
    else:
        for row in verdict["cases"]: print(row["id"],row["original"]["status"],row["next_action"],len(row["decisions"]),"agent decisions")
        print("Missing:",verdict["missing_cases"],"Errors:",verdict["errors"])
    sys.exit(2 if verdict["errors"] or verdict["missing_cases"] else 0)
