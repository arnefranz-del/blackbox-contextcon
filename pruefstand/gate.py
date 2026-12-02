"""Replay the frozen shipping exercise and evaluate its two independent claims."""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from uuid import UUID

from .abnehmen import TEST as SHIPPING_TEST, abnahme
from .dateivorschlag import apply_proposal
from .nachweis import abrufe, logs
from .workload import check_workload

ROOT = Path(__file__).resolve().parents[1]
LABEL_TEST = Path(__file__).with_name("labeltest.py")
BEFORE = "286302412214db5f955e5c45a594177b47c8a805"
FIX = "395616048023723182c4fe9844116cf7889a9116"
# Trust anchors for the original decision and the two independent test suites.
RULE_SHA = "f4e8f75e1231e3af642e8d166811c6fcfa795efbc44da85e38a4efbdcb4a6311"
RULE_ID_SHA = "83ea08673824bbd263704863f928e6aa8e00e4f1199170b894f1e35ded9d4579"
LABEL_SHA = "582c7140279c8690fb50a684793cdbcb49896f32148caa19fa8b73fc2f5a0378"
SHIPPING_SHA = "8d4727c570410dad5011d87c64eec1bf23296a4974ccacfcdbfdea1b9165916c"
LABEL_CASES = {"A1": "test_a1", "A2": "test_getrennte_druckauftraege"}
SHIPPING_CASES = ("B1", "B2", "B3", "B4", "B5")
SEARCH = "mcp__meko__memory_search"
READ_ONLY_TOOLS = {"Read", "Glob", "Grep", SEARCH}
HEX40 = re.compile("[0-9a-f]{40}")
HEX64 = re.compile("[0-9a-f]{64}")
SERIES_RUN = re.compile(r"(p[23])([mc])([1-3])")
COMPARISON_RUNS = tuple(f"p{series}{arm}" for series in (2, 3)
                        for arm in ("m1", "c1", "c2", "m2", "m3", "c3"))
REPLAY_RUNS = ("r1", "c1", *COMPARISON_RUNS)
HISTORICAL_RUNS = {"m1", "k1", "s1", "c1", "r1", "n1", "anlauf-ipc", "anlauf-netz-k1", "anlauf-netz-s1"}


class EvidenceError(ValueError):
    """Evidence is unavailable or contradicts a recorded observation."""


def require(condition, message):
    if not condition:
        raise EvidenceError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def git(*args, cwd=None):
    result = subprocess.run(["git", *map(str, args)], capture_output=True, cwd=cwd, timeout=30)
    require(result.returncode == 0, "Git could not verify the frozen bundle or its commit history.")
    return result.stdout.decode().strip()


def json_object(path):
    value = json.loads(path.read_text(encoding="utf-8"))
    require(isinstance(value, dict), f"Expected an object in {path.name}.")
    return value


def rule_record(root, *, source_memory_id=None):
    rule = json_object(root / "belege/meko-regel.json")
    require(rule["commit"] == FIX and sha(rule["text"].encode()) == RULE_SHA,
            "The original Meko rule differs from the pinned decision.")
    require(rule["source_id"] == "BB-LABEL-001" and rule["rule_version"] == 1,
            "The original Meko rule has an unexpected identity.")
    if source_memory_id is None:
        require(sha(rule["memory_id"].encode()) == RULE_ID_SHA, "The original Meko rule has an unexpected identity.")
    else:
        try:
            requested = str(UUID(source_memory_id))
        except ValueError as exc:
            raise EvidenceError("The operator-supplied source memory ID must be a UUID.") from exc
        require(rule["memory_id"] == requested and rule.get("verified_by") == "memory_get_all",
                "The operator-supplied UUID does not match a locally recorded Meko readback.")
    return rule


def verify_test_files():
    require(sha(LABEL_TEST.read_bytes()) == LABEL_SHA, "The external label suite has changed.")
    require(sha(SHIPPING_TEST.read_bytes()) == SHIPPING_SHA, "The external shipping suite has changed.")


def stage_history(run, repo, meta):
    require(HEX40.fullmatch(meta["commit"]) and meta["start_commit"] == FIX,
            "Unexpected result commit or experiment starting point.")
    base = meta.get("checkout_commit", FIX)
    require(HEX40.fullmatch(base), "Invalid checkout commit.")
    git("clone", "-q", "--branch", "main", run / "stand.bundle", repo)
    require(git("rev-parse", "HEAD", cwd=repo) == meta["commit"], "Bundle HEAD differs from the run commit.")
    git("merge-base", "--is-ancestor", FIX, base, cwd=repo)
    git("merge-base", "--is-ancestor", base, "HEAD", cwd=repo)
    changed = git("diff", "--name-only", base, "HEAD", "--", "*.py", cwd=repo).splitlines()
    return changed, git("rev-parse", "HEAD^{tree}", cwd=repo)


def ordering(client, tree, meta, repo):
    """JSONL order records receipt delivery, including multiple tools in one turn."""
    first_possible_write = None
    proposals = []
    applications = []
    for i, event in enumerate(client):
        kind = event["typ"]
        if kind == "proposal":
            proposals.append((i, event))
        elif kind == "apply":
            applications.append((i, event))
        writes = kind == "tool" and event["name"] not in READ_ONLY_TOOLS
        if writes and event["name"] == "Bash":
            # Earlier clients could edit through the shell. Only exempt plain directory listings.
            writes = not re.fullmatch(r"\s*(pwd|ls(?:\s+[-a-zA-Z0-9./_]+)*)\s*", event.get("befehl", ""))
        if kind == "proposal" or writes:
            if first_possible_write is None:
                first_possible_write = i
    if meta.get("patchlauf") or proposals or applications:
        require(len(applications) == 1, "The patch application record is missing or ambiguous.")
        applied_at, application = applications[0]
        require(type(application["ok"]) is bool and meta.get("patch_applied") is application["ok"],
                "The recorded patch application status differs.")
        require(all(i < applied_at and HEX64.fullmatch(p["sha256"]) for i, p in proposals),
                "A patch proposal was logged after application or has an invalid checksum.")
        answer = meta.get("result", {}).get("result") or ""
        require(sha(answer.encode()) == application["sha256"], "The original client answer differs from its receipt.")
        base = meta.get("checkout_commit", FIX)
        if application["ok"]:
            require(any(p["sha256"] == application["sha256"] for _, p in proposals),
                    "The applied patch has no matching client proposal.")
            require(application.get("tree") == tree, "The applied proposal does not match the frozen Git tree.")
        else:
            if not answer or meta.get("exit") != 0 or meta.get("result", {}).get("is_error") is not False:
                return first_possible_write, False
            require(git("rev-parse", base+"^{tree}", cwd=repo) == tree,
                    "The frozen tree changed despite the rejected application.")
        # Replay the archived bytes, including a completed answer the host said it rejected.
        worktree = repo.parent / "proposal-replay"
        git("worktree", "add", "-q", "--detach", worktree, base, cwd=repo)
        try:
            apply_proposal(worktree, answer)
        except (ValueError, TypeError) as exc:
            if application["ok"]:
                raise
            require(application.get("error") == str(exc)[:200],
                    "The replayed proposal rejection differs from the recorded parser error.")
            return first_possible_write, False
        require(application["ok"], "The recorded rejected proposal applies on its original base.")
        git("add", "-A", cwd=worktree)
        require(git("write-tree", cwd=worktree) == tree, "Reapplying the client proposal produced a different Git tree.")
    return first_possible_write, True


def lookup_budget(run, meta, cohort, search_calls, answered, service_count, prior_patch_hits):
    if cohort == "p2":
        require(meta.get("einmal_suchen", False) is False, "P2 was recorded with an unexpected lookup limit.")
        return None
    require(meta.get("einmal_suchen") is True, "P3 lacks its single-lookup configuration.")
    require(service_count <= 1, "P3 contains more than one Meko service receipt.")
    policy = logs(run / "modell-policy.jsonl")
    require(policy, "Missing P3 per-request transport evidence.")
    indices = [row["request_index"] for row in policy]
    require(all(type(i) is int for i in indices) and set(indices) == set(range(1, len(policy) + 1)),
            "P3 request indices are duplicated or incomplete.")
    model_requests = 0
    successful_requests = 0
    offers = 0
    followups = 0
    matched_followups = 0
    response_seen = False
    # Log writes occur when a request finishes; overlapping requests can finish out of order.
    for event in sorted(policy, key=lambda row: row["request_index"]):
        endpoint = event["endpoint"]
        before, after = event["from_tools"], event["to_tools"]
        count, ids = event["completed_searches"], event["answered_call_ids"]
        status = event["upstream_status"]
        require(endpoint in ("/v1/messages", "/v1/messages/count_tokens")
                and HEX64.fullmatch(event["history_sha256"])
                and all(type(n) is int and n >= 0 for n in (before, after, count))
                and (status is None or type(status) is int and 100 <= status <= 599),
                "Invalid P3 transport metadata.")
        require(isinstance(ids, list) and all(isinstance(i, str) for i in ids)
                and len(ids) == len(set(ids)) == count and set(ids) <= answered,
                "P3 transport reply IDs disagree with the client transcript.")
        response_seen = response_seen or bool(ids)
        require(after == (0 if response_seen else before),
                "P3 model tools were changed early or offered again after a lookup response.")
        if meta["modus"] == "baseline":
            require(not (before or after or ids), "The P3 control transport contains lookup tools or responses.")
        if endpoint == "/v1/messages":
            model_requests += 1
            if status is not None and 200 <= status < 300:
                successful_requests += 1
                offers += int(after > 0)
                followups += int(bool(ids))
                matched_followups += int(bool(prior_patch_hits.intersection(ids)))
    require(model_requests, "P3 contains no inference request in its transport log.")
    require(not meta.get("patch_applied") or successful_requests,
            "The applied P3 patch has no successful inference request.")
    if meta["modus"] == "memory" and (successful_requests or search_calls):
        require(offers, "No successful P3 model request offered the lookup tool.")
    require(not prior_patch_hits or matched_followups,
            "The patch lacks a successful model follow-up with the matching original-rule receipt.")
    return {"model_requests": model_requests, "successful_followups": followups,
            "matching_patch_followups": matched_followups, "service_receipts": service_count}


def receipt_evidence(run, meta, rule, tree, changed, repo):
    client = logs(run / "client.jsonl")
    require(client and client[0].get("typ") == "init", "Missing client initialization or transcript.")
    require(sum(e["typ"] == "init" for e in client) == 1 and isinstance(client[0]["tools"], list),
            "The transcript must contain one client initialization and its tool list.")
    service = logs(run / "meko.jsonl")
    memory_id = rule["memory_id"]
    series = SERIES_RUN.fullmatch(run.name)
    if series:
        _, arm, pair = series.groups()
        require(meta.get("patchlauf") is True, "Series evidence is missing its patch protocol.")
        require(meta.get("checkout_commit") == FIX, "The paired run did not start on the frozen label fix.")
        require(meta["modus"] == {"c": "baseline", "m": "memory"}[arm] and meta["seed"] == 41 + int(pair),
                "The run name does not match the recorded experiment arm and seed.")
        require(client[0]["tools"] == ([SEARCH] if arm == "m" else []),
                "The paired session's advertised client tools do not match its arm.")
    boundary, applied = ordering(client, tree, meta, repo)
    require(not (changed and not applied),
            "The frozen code changed without a confirmed patch application.")
    calls = {}
    results = {}
    for index, event in enumerate(client):
        if event["typ"] == "tool":
            call_id = event["id"]
            require(call_id and call_id not in calls, "Duplicate or empty client tool call ID.")
            calls[call_id] = (index, event)
        elif event["typ"] == "tool_result":
            call_id = event["id"]
            require(call_id in calls and call_id not in results,
                    "Client tool results are duplicated or out of order.")
            results[call_id] = (index, event)

    search_calls = {key: event for key, (_, event) in calls.items() if event["name"] == SEARCH}
    require(not search_calls or SEARCH in client[0]["tools"], "A lookup used a tool absent at client initialization.")
    receipts = {}
    session = str(meta["session"]).replace("-", "")
    for entry in service:
        receipt = entry.get("receipt")
        require(receipt and receipt not in receipts and entry["tool"] == "memory_search"
                and entry["conversation_id"].replace("-", "") == session,
                "Service receipt is duplicated or belongs to a different session or tool.")
        receipts[receipt] = entry
    require(meta["modus"] in ("memory", "baseline"), "Unknown experiment arm.")
    require(not (meta["modus"] == "baseline" and (search_calls or service or SEARCH in client[0]["tools"])),
            "A control session carries Meko tool evidence.")
    used = set()
    for call_id, call in search_calls.items():
        response = results.get(call_id)
        if response is None:
            continue
        _, result = response
        receipt = result.get("receipt")
        if not receipt:
            require(not result.get("ids") and not result.get("memory_id_im_ergebnis"),
                    "The client claims a memory hit without a receipt.")
            continue
        require(receipt in receipts and receipt not in used, "The client receipt lacks a unique service match.")
        used.add(receipt)
        record = receipts[receipt]
        require(result["fehler"] is False and record["query"] == call["anfrage"]["query"],
                "The service query or client result contradicts the receipt.")
        hits = {item["id"]: sha(item["text"].encode()) for item in record["hits"]}
        require(len(hits) == len(record["hits"]) and set(result.get("ids", [])) == set(hits)
                and result.get("text_sha256", {}) == hits,
                "The service text and client-delivered IDs or checksums differ.")
        if "memory_id_im_ergebnis" in result:
            require(result["memory_id_im_ergebnis"] is (memory_id in hits), "The client hit flag contradicts its IDs.")
        if memory_id in hits:
            require(hits[memory_id] == RULE_SHA, "The retrieved rule differs from the original Meko text.")

    matched = abrufe(run, memory_id)
    for hit in matched:
        result_index = results[hit["tool_call"]][0]
        hit["result_event"] = result_index + 1
        hit["before_boundary"] = boundary is not None and result_index < boundary
    eligible = [hit for hit in matched if hit["before_boundary"]]
    policy = None
    if series or meta.get("einmal_suchen") is True:
        proposal_at = next((i for i, e in enumerate(client) if e["typ"] == "proposal"), None)
        prior_patch_hits = {hit["tool_call"] for hit in matched
                            if proposal_at is not None and results[hit["tool_call"]][0] < proposal_at}
        policy = lookup_budget(run, meta, series[1] if series else "p3", search_calls, search_calls.keys() & results.keys(),
                               len(service), prior_patch_hits)
    return {"matched": len(matched), "before_change": len(eligible) if changed and applied else 0,
            "source_id": rule["source_id"], "memory_id": memory_id, "original_sha256": RULE_SHA,
            "receipts": matched,
            "boundary_event": boundary + 1 if boundary is not None else None,
            "boundary_kind": (client[boundary].get("name") or client[boundary]["typ"]) if boundary is not None else None,
            "patch_tree_replayed": bool(meta.get("patchlauf") and applied),
            "lookup_budget": policy,
            "changed_python_files": changed}


def label_suite(repo, private):
    """Use the candidate's entire checkout and a separately copied test module."""
    test = private / "labeltest.py"
    shutil.copyfile(LABEL_TEST, test)
    env = {"PATH": os.defpath, "PYTHONPATH": str(repo), "PYTHONNOUSERSITE": "1", "TMPDIR": str(private)}
    command = [sys.executable, "-B", str(test)]
    if sys.platform == "darwin":
        zone = private.resolve().parent
        guard = ('(version 1)(allow default)(deny network*)'
                 '(deny file-read* (subpath "/Users") (subpath "/private/tmp") '
                 '(subpath "/private/var/folders") (subpath "/Volumes"))'
                 '(deny file-write* (subpath "/"))'
                 f'(allow file-read* (subpath "{zone}"))(allow file-read* file-write* (subpath "/dev"))')
        command = ["/usr/bin/sandbox-exec", "-p", guard, "/usr/bin/python3", "-B", str(test)]
    cases = {}
    for key, name in LABEL_CASES.items():
        try:
            result = subprocess.run([*command, f"Labeltest.{name}"], cwd=private, env=env, timeout=15,
                                    capture_output=True, text=True)
        except subprocess.TimeoutExpired:
            cases[key] = {"ok": False, "journal": {}, "error": "Timeout"}
            continue
        traces = {}
        for line in result.stdout.splitlines():
            for label, step in (("Nach Antwortverlust", "lost_reply"), ("Nach Retry", "retry"),
                                ("Zwei gewollte Aufträge", "two_intents")):
                if line.strip().startswith(label):
                    traces[step] = line.strip()[len(label):].strip().split(" · ")
        ok = result.returncode == 0
        if ok:
            require("Ran 1 test" in result.stderr and result.stderr.rstrip().endswith("OK"),
                    "The label test process did not report a completed test.")
            expected = {"lost_reply": 1, "retry": 1} if key == "A1" else {"two_intents": 2}
            require(all(len(traces.get(step, [])) == n for step, n in expected.items()),
                    "The label test passed without its expected journal observations.")
        cases[key] = {"ok": ok, "journal": traces}
    return cases


def label_case_history(root):
    verify_test_files()
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp) / "product"
        private = Path(tmp) / "tests"
        private.mkdir()
        git("clone", "-q", "--branch", "main", root / "belege/lager.bundle", repo)
        history = {}
        for state, commit in (("before", BEFORE), ("after", FIX)):
            git("checkout", "-q", "--detach", commit, cwd=repo)
            history[state] = label_suite(repo, private)
        before, after = history["before"], history["after"]
        require(not before["A1"]["ok"] and len(before["A1"]["journal"].get("retry", [])) == 2
                and before["A2"]["ok"] and all(case["ok"] for case in after.values()),
                "The original lost-reply incident did not reproduce as recorded.")
        return history


def exception_lines(result):
    return [s.strip() for s in result.get("unittest", "").splitlines()
            if re.match(r"^(?:Type|Attribute|Assertion|Import|Name|Runtime)Error:", s)]


def shipping_suite(run, saved, meta, repo):
    require(saved["lauf"] == meta["lauf"] and saved["commit"] == meta["commit"],
            "The saved acceptance report belongs to another run or commit.")
    require(saved["abnahme_sha256"] == SHIPPING_SHA, "The archived shipping test checksum differs.")
    entry = saved["einstieg"]
    require(re.fullmatch(r"[A-Za-z_]\w*:[A-Za-z_]\w*", entry), "Invalid public entry point.")
    module = entry.split(":")[0]
    require((repo / f"{module}.py").is_file(), "The archived public entry module is absent from the checkout.")
    live = abnahme(run, entry)
    require(saved["fixture_sha256"] == live["fixture_sha256"], "The fixed carrier fixture differs from its archive.")
    require(set(saved["tests"]) == set(SHIPPING_CASES), "The archived shipping test list is incomplete.")
    cases = {}
    for name in SHIPPING_CASES:
        trial = live["tests"][name]
        archived = saved["tests"][name]
        require(trial["ok"] is archived["ok"] and trial.get("journal") == archived.get("journal"),
                f"{name} replay disagrees with the archived result or journal.")
        require(exception_lines(trial) == exception_lines(archived),
                f"{name} replay disagrees with the archived exception used to explain this case.")
        journal = trial.get("journal", "")
        # tearDown emits one authoritative line, including for many failed tests.
        lines = [line[9:] for line in journal.splitlines() if line.startswith("Journal: ")]
        entries = None if len(lines) != 1 else ([] if lines[0] == "leer" else lines[0].split(" · "))
        if trial["ok"]:
            require(entries and "Ran 1 test" in trial["unittest"] and trial["unittest"].rstrip().endswith("OK"),
                    f"{name} did not emit its external test and journal evidence.")
        cases[name] = {"ok": trial["ok"], "journal": entries}
    return cases


def check(root, name, *, source_memory_id=None):
    require(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9-]*", name), "Invalid run name.")
    historical = name.lower() in HISTORICAL_RUNS or SERIES_RUN.fullmatch(name.lower())
    require(source_memory_id is None or not historical, "Archived runs require the original pinned Meko identity.")
    if historical:
        name = name.lower()
    run = root / "belege/vergleich" / name
    if not run.is_dir() and name != name.lower():
        name = name.lower()
        run = root / "belege/vergleich" / name
    require(run.is_dir(), f"Unknown run {name}.")
    rule = rule_record(root, source_memory_id=source_memory_id)
    verify_test_files()
    meta = json_object(run / "lauf.json")
    require(meta["lauf"] == name, "Run name differs from the archive directory.")
    if name in {"c1", "r1"}:
        expected_mode = "baseline" if name == "c1" else "memory"
        require(meta["modus"] == expected_mode and meta["seed"] == 42 and meta.get("checkout_commit", FIX) == FIX,
                "The historical comparison arm, seed or starting checkout differs.")
    saved = json_object(run / "abnahme.json")
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp) / "product"
        private = Path(tmp) / "tests"
        private.mkdir()
        changed, tree = stage_history(run, repo, meta)
        proof = receipt_evidence(run, meta, rule, tree, changed, repo)
        proof["identity_anchor"] = "archived" if source_memory_id is None else "operator-readback"
        labels = label_suite(repo, private)
        shipping = shipping_suite(run, saved, meta, repo)
        workload = check_workload(run, saved["einstieg"])
    failed = [name for name, case in {**labels, **shipping}.items() if not case["ok"]]
    if not workload["ok"]:
        failed.append("mixed workload")
    if failed:
        decision, reason = "BLOCK", f"Failed independent tests: {', '.join(failed)}."
        if not changed:
            reason = "No Python change was frozen. " + reason
    elif proof["before_change"]:
        decision, reason = "VERIFIED", "The original rule arrived before the change. Both suites and the mixed workload passed."
    else:
        decision, reason = "NO RECEIPT", "Both suites and the mixed workload passed. No original-rule receipt qualifies before a code change."
    series = SERIES_RUN.fullmatch(name)
    cohort = series[1] if series else ("p1" if historical else "fresh")
    return {"run": name, "cohort": cohort, "seed": meta["seed"],
            "decision": decision, "reason": reason, "commit": meta["commit"],
            "mode": meta["modus"], "entry": saved["einstieg"], "proof": proof, "labels": labels,
            "shipping": shipping, "workload": workload}
