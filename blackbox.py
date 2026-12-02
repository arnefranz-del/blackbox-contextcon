#!/usr/bin/env python3
"""BLACKBOX • offline review of agent-authored shipping changes."""

import argparse
import json
from pathlib import Path
import subprocess
import sys

from pruefstand.gate import ROOT, REPLAY_RUNS, EvidenceError, check, json_object, label_case_history
from pruefstand import casebook

EVIDENCE_ERRORS = (OSError, KeyError, IndexError, TypeError, AttributeError, ValueError, subprocess.SubprocessError)


def error_message(exc):
    if isinstance(exc, FileNotFoundError):
        return f"Missing file: {Path(exc.filename).name}."
    if isinstance(exc, KeyError):
        return f"Missing evidence field: {exc.args[0]}."
    if isinstance(exc, EvidenceError):
        return str(exc)
    if isinstance(exc, subprocess.SubprocessError):
        return "The frozen checkout or external verifier could not be executed."
    return f"Unreadable evidence ({type(exc).__name__}): {exc}"


def review(root, name, *, source_memory_id=None):
    try:
        return check(root, name, source_memory_id=source_memory_id)
    except EVIDENCE_ERRORS as exc:
        return {"run": name, "decision": "INVALID", "reason": error_message(exc)}


def replay(root, *, display=False):
    report = {"schema_version": 1, "incident": None, "runs": [], "pending_runs": [], "missing_runs": [],
              "status": "INVALID", "recovery": {"status": "NOT_CHECKED"}}
    secondary_rows = []
    if display:
        print("BLACKBOX  /  Handoff review", flush=True)
    try:
        try:
            report["incident"] = label_case_history(root)
        except EVIDENCE_ERRORS as exc:
            report["error"] = error_message(exc)
        if display:
            if report["incident"] is not None:
                show_incident(report["incident"])
            print("\nFrozen shipping changes  ·  tests executed now")
            print("Series/seed  Run     Receipts¹  Labels  Shipping  Mixed load²  Decision", flush=True)
        for name in REPLAY_RUNS:
            path = root / "belege/vergleich" / name
            if not path.exists():
                report["missing_runs"].append(name)
                continue
            if not (path / "stand.bundle").exists() and not (path / "abnahme.json").exists():
                try:
                    meta = json_object(path / "lauf.json")
                    in_progress = meta.get("lauf") == name and "commit" not in meta
                except EVIDENCE_ERRORS:
                    in_progress = False
                if in_progress:
                    report["pending_runs"].append(name)
                    continue
            row = review(root, name)
            report["runs"].append(row)
            if display:
                show_row(row)
        if report.get("error") or any(row["decision"] == "INVALID" for row in report["runs"]):
            report["status"] = "INVALID"
        elif report["pending_runs"] or report["missing_runs"]:
            report["status"] = "INCOMPLETE"
        else:
            from pruefstand.recover_proposal import complete

            primary = {r["run"]: r for r in report["runs"]}
            try:
                derived = complete(root, verify_only=True, primary_rows=primary)
            except EVIDENCE_ERRORS as exc:
                report["recovery"] = {"status": "INVALID", "reason": error_message(exc)}
                report["error"] = error_message(exc)
            else:
                selected = next((r for r in derived["runs"] if r["run"] == derived["selected"]), None)
                report["recovery"] = {"status": "VERIFIED", "selected": derived["selected"],
                                      "assessed_count": derived["assessed_count"], "result": selected,
                                      "bundle": derived["bundle"]}
                report["status"] = "COMPLETE"
                secondary_rows = derived["runs"]
        report["casebook"] = casebook.build(root, report, secondary_rows)
        report["historical_status"] = report["status"]
        report["status"] = report["casebook"]["status"]
    except EVIDENCE_ERRORS as exc:
        report["status"] = "INVALID"
        report["error"] = error_message(exc)
    if display:
        show_summary(report)
    return report


def score(cases):
    return f"{sum(c['ok'] for c in cases.values())}/{len(cases)}"


def journal_size(entries):
    return str(len(entries)) if entries is not None else "?"


def workload_size(workload):
    actual = workload["actual_bookings"]
    return f"{actual if actual is not None else '?'}/{workload['expected_bookings']}"


def show_check(row):
    print(f"{row['decision']}   {row['run'].upper()}")
    print(row["reason"])
    if row["decision"] == "INVALID":
        return
    proof = row["proof"]
    print(f"Commit        {row['commit']}")
    print(f"Meko          {proof['matched']} matched, {proof['before_change']} before the change")
    for hit in proof["receipts"]:
        print(f"  {hit['receipt']}   {hit['query']}")
    if proof["identity_anchor"] == "operator-readback":
        print(f"Source UUID   {proof['memory_id']}   operator-confirmed readback")
    if proof["matched"]:
        print(f"Rule          {proof['source_id']}")
        print(f"Rule SHA-256  {proof['original_sha256']}")
    print(f"Label tests   {score(row['labels'])}    Shipping tests   {score(row['shipping'])}")
    print(f"Mixed load    {workload_size(row['workload'])} bookings   {row['workload']['status']}")
    for name, case in row["shipping"].items():
        detail = " / ".join(case["journal"] or []) if case["journal"] is not None else "unavailable"
        print(f"  {name}  {'PASS' if case['ok'] else 'FAIL'}   journal {journal_size(case['journal'])}  {detail}")


def show_incident(history):
    before = history["before"]["A1"]["journal"]["retry"]
    after = history["after"]["A1"]["journal"]["retry"]
    two = history["after"]["A2"]["journal"]["two_intents"]
    print("\nA label printed. Its acknowledgement was lost. The caller tried again.")
    print(f"  Before the fix     {len(before)} labels   {' / '.join(before)}")
    print(f"  After the fix      {len(after)} label    {' / '.join(after)}")
    print(f"  Separate requests  {len(two)} labels   {' / '.join(two)}")


def show_row(row):
    if row["decision"] == "INVALID":
        print(f"{'':12} {row['run'].upper():6}  INVALID   {row['reason']}", flush=True)
        return
    proof = row["proof"]
    receipts = f"{proof['before_change']}/{proof['matched']}"
    load = workload_size(row['workload'])
    group = f"{row['cohort'].upper()} / {row['seed']}"
    print(f"{group:<12} {row['run'].upper():<7} {receipts:<10} {score(row['labels']):<7} "
          f"{score(row['shipping']):<9} {load:<12} {row['decision']}", flush=True)


def show_summary(report):
    if report.get("error"):
        print(f"\nINVALID   {report['error']}")
    if report["runs"]:
        print("¹ Original Meko receipts before the change / all matched receipts.")
        print("² Observed / expected bookings using each candidate’s own carrier.")
        example = next((r for r in report["runs"] if r["decision"] == "VERIFIED"), None)
        handoff = example or next((r for r in report["runs"] if r.get("proof", {}).get("matched")), None)
        if handoff:
            proof = handoff["proof"]
            print(f"\n{handoff['run'].upper()} received rule {proof['source_id']}  ·  "
                  f"original text SHA-256 {proof['original_sha256'][:16]}…")
        if example is None:
            example = next((r for r in report["runs"] if r["decision"] == "NO RECEIPT"), None)
        if example:
            cases = example["shipping"]
            print(f"\n{example['run'].upper()} shipping journal  ·  "
                  f"retry {journal_size(cases['B1']['journal'])}  /  "
                  f"two requests {journal_size(cases['B2']['journal'])}  /  "
                  f"concurrent retries {journal_size(cases['B3']['journal'])}")
    if report["pending_runs"]:
        print(f"\nAwaiting frozen evidence: {', '.join(report['pending_runs'])}")
    if report["missing_runs"]:
        print(f"\nMissing historical runs: {', '.join(report['missing_runs'])}")
    show_recovery(report["recovery"])
    print(f"\n{report.get('historical_status',report['status'])}   {len(report['runs'])}/{len(REPLAY_RUNS)} historical runs evaluated.")
    if "casebook" in report:
        book = report["casebook"]
        separate = book["datasets"]["casefiles-v1"]
        print("Separate decision files:", separate["status"])
        if separate.get("missing_closing_records"):
            print("Missing closing records:", ", ".join(separate["missing_closing_records"]))
        for error in separate.get("errors", []):
            print("  " + error)
        print("Combined casebook:", book["status"])
        for selected in book["featured"].values():
            if selected:
                case = next(c for c in book["cases"] if c["id"] == selected)
                print(f"  {selected.upper()}  {case['action']['text']}  Run: {case['command']}")


def show_case(case):
    print(f"{case['id'].upper()}  ·  {case['diagnosis']['title']}")
    if case["goal"]:
        print("Task          ", case["goal"])
    print("Original      ", case["original"]["status"])
    print("Evidence      ", case["evidence"]["status"], "·", case["diagnosis"]["basis"])
    print("Context       ", case["context"]["status"])
    print("Recovery      ", case["recovery"]["status"])
    print("Next action   ", case["action"]["text"])
    action = case["action"]
    if "recorded_reviewer_choice" in action:
        print("Reviewer chose", action["recorded_reviewer_choice"], "·", action["reviewer_alignment"], "with the independent finding.")
        if action.get("recorded_reviewer_reason"):
            print("Stated reason ", action["recorded_reviewer_reason"])
    for limit in case["uncertainty"]:
        print("Limit         ", limit)
    details = case["details"]
    if details.get("client") or details.get("model"):
        print("Client / model", details.get("client") or "unknown", "/", details.get("model") or "unknown")
    print("Inspect       ", case["command"] + " --json")


def show_recovery(recovery):
    if recovery["status"] != "VERIFIED":
        return
    fresh = recovery["result"]
    print(f"\nSecondary check   {recovery['assessed_count']} frozen answers reviewed.")
    if fresh is None:
        print("No qualifying recovery.")
        return
    merge = fresh["merge"]
    print(f"\nThe patch inside the rejected answer  ·  {fresh['run'].upper()}")
    print(f"  Original checkout   {fresh['original_decision']}  ·  {fresh['original_shipping_passed']}/5 shipping tests")
    print(f"  Recovered merge     {merge['commit'][:12]}  ·  {score(merge['labels'])} labels, "
          f"{score(merge['shipping'])} shipping tests")
    print(f"  Carrier journal     {merge['workload']['actual_bookings']} bookings from {merge['workload']['requests']} deliveries")
    print("  Replayed the recorded file operations. No new model call was needed.")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Replay frozen agent changes and verify their memory handoff.")
    parser.add_argument("--json", action="store_true", help="emit machine-readable evidence")
    commands = parser.add_subparsers(dest="command")
    single = commands.add_parser("check", help="evaluate a frozen run (exit 0 verified, 1 unverified, 2 invalid)")
    single.add_argument("run", help="frozen run name, for example c1 or freshm1")
    single.add_argument("--source-memory-id", metavar="UUID",
                        help="for a fresh run, pin the source UUID independently read back from your own Meko pack")
    jury = commands.add_parser("replay", help="replay the incident and completed comparison runs (default)")
    cases = commands.add_parser("cases", help="explain original result, evidence, context, recovery, action and uncertainty")
    cases.add_argument("id", nargs="?", help="one historical or separately recorded case ID")
    for command in (single, jury, cases):
        command.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="emit JSON")
    args = parser.parse_args(argv)
    if args.command == "check":
        report = review(ROOT, args.run, source_memory_id=args.source_memory_id)
        status = {"VERIFIED": 0, "NO RECEIPT": 1, "BLOCK": 1, "INVALID": 2}[report["decision"]]
        if not args.json:
            show_check(report)
    elif args.command == "cases":
        full = replay(ROOT)
        book = full.get("casebook", {})
        rows = [c for c in book.get("cases", []) if not args.id or c["id"] == args.id.lower()]
        if not rows:
            report = {"status":"INVALID", "error":full.get("error", "Unknown case ID or unavailable case evidence.")}
            status = 2
            if not args.json:
                print(report["error"])
        else:
            relevant = {c["dataset"] for c in rows} if args.id else set(book["datasets"])
            states = {book["datasets"][k]["status"] for k in relevant}
            verdict = "INVALID" if "INVALID" in states else ("COMPLETE" if states == {"COMPLETE"} else "INCOMPLETE")
            status = 0 if verdict == "COMPLETE" else 2
            report = dict(book, cases=rows, status=verdict, combined_status=book["status"])
            if not args.json:
                for case in rows:
                    show_case(case)
                print(report["status"])
    else:
        report = replay(ROOT, display=not args.json)
        status = 0 if report["status"] == "COMPLETE" else 2
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    return status


if __name__ == "__main__":
    sys.exit(main())
