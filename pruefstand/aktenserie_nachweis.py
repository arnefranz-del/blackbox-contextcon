"""Bind the registered offline replay to the visible actions and Meko tool returns."""
import argparse
import base64
from pathlib import Path
import json
import re
import sys
import tempfile

if __package__:
    from . import aktenserie_pruefen as frozen
else:
    import aktenserie_pruefen as frozen

ACTIONS = {"accept", "repair", "restore", "request_evidence"}


def public_base(root,plan):
    with tempfile.TemporaryDirectory() as temp:
        product=Path(temp)/"product"
        frozen.git(None,"clone","-qb","main",root/"neue_akten/basis.bundle",product)
        head=frozen.git(product,"rev-parse","HEAD").decode().strip()
        frozen.require(head==plan["base"]==frozen.BASE,"Manifest and cloned base commit differ.")
        return (product/"README.md").read_text(), (product/"lager.py").read_text()


def model_identity(root, sessions):
    provenance = frozen.read(root/"neue_akten/model-provenance.json")
    for role,session in sessions.items():
        entry=provenance[role]
        manifest=json.loads(entry["local_manifest_utf8"])
        weight=[layer["digest"] for layer in manifest["layers"] if layer["mediaType"]=="application/vnd.ollama.image.model"]
        frozen.require(frozen.digest(entry["local_manifest_utf8"])==entry["manifest_sha256"] and
                       "sha256:"+frozen.digest(entry["config_utf8"])==manifest["config"]["digest"] and
                       weight==["sha256:"+session["gguf_sha256"]] and entry["alias"]==session["model"],
                       "Session model differs from its locally recorded registry manifest.")


def binding(root, plan, task, row, product=None):
    folder = root/"neue_akten"/task["id"]
    trace = frozen.read(folder/"trace.json")
    meta = frozen.read(folder/"meta.json")
    events = [(e["type"], e.get("name",e.get("stage",e.get("phase")))) for e in trace]
    order = [("tool","conversation_create"),("model","lookup"),("tool","memory_search"),("model","author"),
             ("apply","original"),("tests","original")]
    if task["condition"] == "legacy_transport_fixture":
        order += [("apply","recovery"),("tests","recovery")]
    order += [("tool","artifact_put"),("tool","conversation_create"),("tool","artifact_get"),("model","probe"),
              ("tool","warehouse_probe"),("model","disposition")]
    frozen.require(events == order, "Unexpected, duplicate or out-of-order event.")
    turns = {e["stage"]:e for e in trace if e["type"]=="model"}
    if product is not None:
        readme,source=product
        visible=turns["lookup"]["messages"][-1]["content"]
        frozen.require(visible.startswith(task["task"]+"\n\nCurrent README.md:\n"+readme+"\nCurrent lager.py:\n"+source+"\n"),
                       "Visible assignment or base source differs from the manifest and bundle.")
    frozen.require(plan["frozen_utc"] <= meta["started_utc"] <= trace[0]["utc"] and
                   trace[-1]["utc"] <= meta["finished_utc"],"Freeze or session times differ.")
    tools = {e["name"]:e for e in trace if e["type"]=="tool"}
    roles = meta["sessions"]
    model_identity(root,roles)
    frozen.require(set(roles)=={"author","reviewer"} and roles["author"]["session_id"] != roles["reviewer"]["session_id"]
                   and roles["author"]["gguf_sha256"] != roles["reviewer"]["gguf_sha256"],
                   "Separate author/reviewer identity or weights missing.")
    for role,event in zip(("author","reviewer"),(e for e in trace if e.get("name")=="conversation_create")):
        frozen.require(event["args"]["session_id"] == roles[role]["session_id"] and
                       event["return"]["conversation_id"] == roles[role]["conversation_id"] == event["conversation"],
                       "Conversation creation and recorded session differ.")
    search, put, get = tools["memory_search"],tools["artifact_put"],tools["artifact_get"]
    for e, role in ((search,"author"),(put,"author"),(get,"reviewer")):
        frozen.require(e["args"]["conversation_id"] == e["conversation"] == roles[role]["conversation_id"] and
                       e["args"]["agent_id"] == "blackbox-"+role and
                       re.fullmatch(r"[0-9a-f]{64}",e["upstream_payload_sha256"]),
                       "Dispatched Meko call does not match its session or upstream fingerprint.")
    hits = json.loads(search["return_text"])
    frozen.require(search["return"] == hits and list(hits)==["results"] and
                   all(set(h)=={"id","text"} and h["id"]==plan["public_memory_id"] and
                       frozen.digest(h["text"])==plan["public_rule_sha256"] for h in hits["results"]),
                   "Visible memory return differs from the registered public source.")
    hbytes = (folder/"handoff.json").read_bytes()
    frozen.require(base64.b64decode(put["args"]["content_base64"],validate=True)==hbytes and
                   get["return"].encode()==hbytes and json.loads(put["return_text"])==put["return"],
                   "Meko input, acknowledgement or returned handoff differs.")
    for e in (x for x in trace if x["type"] in ("apply","tests")):
        summary = row["original"] if e["phase"]=="original" else row["recovery"]
        frozen.require((e["rows"]==summary["tests"]) if e["type"]=="tests" else
                       (e["tree"]==summary["tree"] and e["parser"]==summary["parser"] and e["diff_sha256"]==summary["diff_sha256"]),
                       "Recorded apply or test event differs from the re-execution.")
    alternatives = {"lookup":None,"author":("decision",{"implement","defer"}),
                    "probe":("probe",set(frozen.PROBES)),"disposition":("action",ACTIONS)}
    for stage,event in turns.items():
        req = json.loads(event["request_bytes"])
        resp = json.loads(event["response_bytes"])
        action = json.loads(event["answer"])
        role = "author" if stage in ("lookup","author") else "reviewer"
        frozen.require(resp["model"]==roles[role]["model"]==req["model"] and role==event["role"]
                       and event["started_utc"]<=event["utc"] and
                       isinstance(action.get("reason"),str) and bool(action["reason"].strip()),
                       "Model identity, timing or visible justification unavailable.")
        if alternatives[stage]:
            key,allowed = alternatives[stage]
            options = req["response_format"]["json_schema"]["schema"]["properties"][key]["enum"]
            frozen.require(len(options)==len(allowed) and set(options)==allowed and action[key] in allowed,
                           "The recorded answer was outside the choices or the choices were restricted.")
        if stage in ("author","disposition"):
            previous = turns["lookup" if stage=="author" else "probe"]
            previous_messages = previous["messages"]+[{"role":"assistant","content":previous["answer"]}]
            delivered = search["return_text"] if stage=="author" else tools["warehouse_probe"]["return_text"]
            frozen.require(event["messages"][:-2]==previous_messages and event["messages"][-2]=={"role":"user","content":delivered},
                           "Exact previous turn or visible tool return is absent from the follow-up.")
    proposal = json.loads(turns["author"]["answer"])
    source = proposal["source"]
    concrete = isinstance(source,str) and bool(source.strip()) if proposal["decision"]=="implement" else source==""
    frozen.require(concrete, "Author decision lacks corresponding implementation or explicit deferral.")
    for decision in row["decisions"]:
        turn=turns[decision["stage"]]
        decision.update(trace_sequence=turn["seq"],utc=turn["utc"],role=turn["role"],
                        model=roles[turn["role"]]["model"])
    row["decisions"][0].update(implementation_source=source,reference="original-answer.txt")
    row["decisions"][1].update(alternatives=list(frozen.PROBES),observed_return=tools["warehouse_probe"]["return"])
    row["decisions"][2].update(alternatives=sorted(ACTIONS))
    row["context"]["matched_reference"]=bool(hits["results"])
    row["evidence"]["reviewer_copy"]=json.loads(hbytes)["review_copy"]
    return row


def scan(root=frozen.ROOT):
    root = Path(root)
    report = frozen.scan(root)
    if not report["cases"]:
        return report
    plan = frozen.read(root/"neue_akten/manifest.json")
    tasks = {task["id"]:task for task in plan["cases"]}
    try:
        product=public_base(root,plan)
    except (OSError,KeyError,ValueError,frozen.subprocess.SubprocessError) as error:
        report["cases"]=[]
        report["errors"].append(str(error))
        return report
    verified = []
    for row in report["cases"]:
        try:
            verified.append(binding(root,plan,tasks[row["id"]],row,product))
        except (KeyError,TypeError,ValueError,OSError,IndexError) as error:
            report["errors"].append(f'{row["id"]}: {type(error).__name__}: {error}')
    previous_end = plan["frozen_utc"]
    used_sessions = set()
    for row in verified:
        meta=frozen.read(root/"neue_akten"/row["id"]/"meta.json")
        ids={s["conversation_id"] for s in meta["sessions"].values()}
        if len(ids)!=2 or ids & used_sessions or meta["started_utc"] < previous_end:
            report["errors"].append(row["id"]+": repeated conversation or overlapping series chronology")
        previous_end=meta["finished_utc"]
        used_sessions.update(ids)
    report["cases"]=verified
    return report


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json",action="store_true")
    opts=parser.parse_args()
    result=scan()
    if opts.json:
        print(json.dumps(result,ensure_ascii=False,indent=2))
    else:
        for case in result["cases"]:
            print(case["id"],case["original"]["status"],case["next_action"],len(case["decisions"]),"agent decisions")
        print("Missing:",result["missing_cases"],"Errors:",result["errors"])
    sys.exit(2 if result["missing_cases"] or result["errors"] else 0)
