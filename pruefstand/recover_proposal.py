"""Secondary, offline recovery of literal file operations in frozen final answers."""

import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pruefstand import gate
from pruefstand.abnehmen import abnahme, einzelner_einstieg
from pruefstand.dateivorschlag import apply_proposal
from pruefstand.workload import check_workload


RUNS = gate.COMPARISON_RUNS
MARKERS = ("<tool_call>", "<function=changes>", "</function>", "</tool_call>")
WRAPPER = re.compile(r"<tool_call>\s*<function=changes>\s*(\[.*\])\s*</function>\s*</tool_call>", re.DOTALL)
REPORT = "phase2-rettung.json"
BUNDLE = "phase2-rettung.bundle"


class FormatError(ValueError):
    pass


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise FormatError("Duplicate JSON field in an operation.")
        result[key] = value
    return result


def standalone_block(answer, start, end):
    """Accept a literal block on its own lines, outside Markdown code fences."""
    prefix = answer[:start]
    before = prefix.rsplit("\n", 1)[-1]
    if before or answer[end:].strip():
        return False
    fence = ""
    for line in prefix.splitlines():
        match = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", line)
        if match:
            marker, tail = match.groups()
            if not fence:
                fence = marker
            elif marker.startswith(fence) and not tail.strip():
                fence = ""
    return not fence


def decode(answer):
    """Allow one complete literal wrapper. Prose and code fences are never executable input."""
    markers = re.findall(r"</?(?:tool_call|function)\b", answer)
    if not markers:
        return None
    if (len(markers) == 4 and all(answer.count(token) == 1 for token in ("<tool_call>", "</function>", "</tool_call>"))
            and "<function=changes>" not in answer):
        raise FormatError("The tool block has no literal <function=changes> array.")
    if len(markers) != 4 or any(answer.count(token) != 1 for token in MARKERS):
        raise FormatError("Incomplete or ambiguous literal tool wrapper.")
    wrapped = WRAPPER.search(answer)
    if not wrapped:
        raise FormatError("Expected one complete literal changes array.")
    if not standalone_block(answer, wrapped.start(), wrapped.end()):
        raise FormatError("The literal tool wrapper must stand on its own outside quoted code.")
    if re.search(r'"changes"\s*:\s*\[', answer[:wrapped.start()] + answer[wrapped.end():]):
        raise FormatError("A second changes payload appears outside the literal tool wrapper.")
    outside = answer[:wrapped.start()] + answer[wrapped.end():]
    for start in re.finditer(r"\[\s*\{", outside):
        try:
            extra, _ = json.JSONDecoder().raw_decode(outside[start.start():])
        except ValueError:
            if re.match(r'\[\s*\{\s*"(?:op|file|text|old)"\s*:', outside[start.start():]):
                raise FormatError("An incomplete competing operation list appears outside the wrapper.")
            continue
        if any(isinstance(item, dict) and {"file", "op"} <= item.keys() for item in extra):
            raise FormatError("A second operation list appears outside the literal tool wrapper.")
    raw = wrapped.group(1)
    try:
        ops = json.loads(raw, object_pairs_hook=unique_keys)
    except ValueError as exc:
        raise FormatError("Invalid or ambiguous JSON in the literal array.") from exc
    if not isinstance(ops, list) or not 1 <= len(ops) <= 12:
        raise FormatError("Expected one to twelve literal file operations.")
    for op in ops:
        if not isinstance(op, dict) or not all(isinstance(v, str) for v in op.values()):
            raise FormatError("File operations must have string fields.")
        try:
            for value in op.values():
                value.encode("utf-8")
        except UnicodeError as exc:
            raise FormatError("An operation string cannot be represented as UTF-8.") from exc
        fields = {"file", "op", "text"}
        if op.get("op") == "replace":
            fields.add("old")
        if op.get("op") not in {"append", "replace", "create"} or set(op) != fields:
            raise FormatError("Unknown operation or unexpected fields.")
    # Pass the original JSON bytes to the original validator, adding only its expected object envelope.
    return raw, ops


def digest(text):
    return gate.sha(text.encode("utf-8"))


def operation_proof(raw, ops):
    return {"array_sha256": digest(raw), "operations": [
        {"file": op["file"], "op": op["op"], "text_bytes": len(op["text"].encode()),
         "text_sha256": digest(op["text"]), **({"old_sha256": digest(op["old"])} if "old" in op else {})}
        for op in ops]}


def commit_git(repo, utc, *args):
    # Use a stable author, recorded run date and deterministic commit messages for replay.
    datetime.fromisoformat(utc)
    env = {"PATH": os.environ.get("PATH", os.defpath), "LANG": "C", "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_AUTHOR_NAME": "BLACKBOX Build", "GIT_COMMITTER_NAME": "BLACKBOX Build",
           "GIT_AUTHOR_EMAIL": "build@blackbox.invalid", "GIT_COMMITTER_EMAIL": "build@blackbox.invalid",
           "GIT_AUTHOR_DATE": utc, "GIT_COMMITTER_DATE": utc}
    p = subprocess.run(["git", "-c", "core.hooksPath=" + os.devnull, "-c", "commit.gpgsign=false", *args], cwd=repo,
                       env=env, check=True, capture_output=True, text=True, timeout=30)
    return p.stdout.strip()


def product_tests(repo, archive, entry=None):
    """Test the exact tree in a standalone bundle, including the candidate's own carrier."""
    archive.mkdir()
    head = gate.git("rev-parse", "HEAD", cwd=repo)
    gate.git("bundle", "create", archive / "stand.bundle", "main", cwd=repo)
    (archive / "lauf.json").write_text(json.dumps({"lauf": "secondary", "commit": head, "start_commit": gate.FIX}))
    try:
        entry = entry or einzelner_einstieg(archive)
    except (ValueError, SyntaxError):
        return {"ok": False, "commit": head, "reason": "No unique public two-input shipping function."}
    with tempfile.TemporaryDirectory() as wd:
        private = Path(wd) / "tests"
        private.mkdir()
        observed = Path(wd) / "candidate"
        gate.git("clone", "-qb", "main", archive / "stand.bundle", observed)
        gate.require(gate.git("rev-parse", "HEAD", cwd=observed) == head, "Recovery test checkout mismatch.")
        labels = gate.label_suite(observed, private)
    shipping = abnahme(archive, entry)
    bookings = {}
    for case in gate.SHIPPING_CASES:
        result = shipping["tests"][case]
        lines = [s[9:] for s in result.get("journal", "").splitlines() if s.startswith("Journal: ")]
        journal = None if len(lines) != 1 else ([] if lines[0] == "leer" else lines[0].split(" · "))
        if result["ok"]:
            gate.require(journal and "Ran 1 test" in result["unittest"] and result["unittest"].rstrip().endswith("OK"),
                         "Shipping test did not produce its independent journal.")
        bookings[case] = {"ok": result["ok"], "journal": journal}
    work = check_workload(archive, entry)
    return {"ok": all(c["ok"] for c in [*labels.values(), *bookings.values()]) and work["ok"],
            "commit": head, "entry": entry, "labels": labels, "shipping": bookings, "workload": work,
            "label_suite_sha256": gate.LABEL_SHA, "shipping_suite_sha256": shipping["abnahme_sha256"],
            "fixture_sha256": shipping["fixture_sha256"]}


def inspect_run(root, name, workspace, merge_available, *, primary=None):
    run = root / "belege/vergleich" / name
    meta = gate.json_object(run / "lauf.json")
    gate.require(meta["lauf"] == name and name in RUNS, "Historic run name mismatch.")
    # The historical gate replays the PRIMARY result unchanged and checks the full evidence chain.
    original = gate.check(root, name) if primary is None else primary
    gate.require(original["run"] == name and original["commit"] == meta["commit"],
                 "The primary decision belongs to another run or commit.")
    answer = (meta.get("result") or {}).get("result") or ""
    sha = digest(answer)
    row = {"run": name, "original_commit": meta["commit"], "original_decision": original["decision"],
           "original_shipping_passed": sum(t["ok"] for t in original["shipping"].values()),
           "answer_sha256": sha, "original_patch_applied": meta["patch_applied"]}
    if meta["patch_applied"]:
        return dict(row, status="already_applied")
    try:
        parsed = decode(answer)
    except FormatError as exc:
        return dict(row, status="rejected_format", reason=str(exc))
    if not parsed:
        return dict(row, status="no_enclosed_operations")
    raw, ops = parsed
    row.update(operation_proof(raw, ops))
    log = gate.logs(run / "client.jsonl")
    proposal = [i + 1 for i, e in enumerate(log) if e["typ"] == "proposal" and e["sha256"] == sha]
    if len(proposal) != 1:
        return dict(row, status="unbound_original_proposal")
    hits = [h for h in original["proof"]["receipts"] if h["before_boundary"] and h["result_event"] < proposal[0]]
    if not hits or meta["modus"] != "memory":
        return dict(row, status="no_preproposal_source")
    if meta.get("exit") != 0 or (meta.get("result") or {}).get("is_error") is not False:
        return dict(row, status="incomplete_answer")
    hit = hits[0]
    call_event = next(i + 1 for i, e in enumerate(log) if e["typ"] == "tool" and e["id"] == hit["tool_call"])
    apply_event = next(i + 1 for i, e in enumerate(log) if e["typ"] == "apply")
    row["handoff"] = dict(hit, tool_event=call_event, proposal_event=proposal[0],
                          primary_apply_event=apply_event,
                          source_id=original["proof"]["source_id"], memory_id=original["proof"]["memory_id"],
                          lookup_budget=original["proof"]["lookup_budget"])
    workspace.mkdir()
    repo = workspace / "product"
    gate.git("clone", "-qb", "main", run / "stand.bundle", repo)
    gate.require(gate.git("rev-parse", "HEAD", cwd=repo) == meta["commit"] and
                 gate.git("rev-parse", "HEAD^{tree}", cwd=repo) == gate.git("rev-parse", gate.FIX+"^{tree}", cwd=repo),
                 "The rejected primary run did not leave the exact starting tree.")
    gate.git("checkout", "-q", "-B", "main", gate.FIX, cwd=repo)
    try:
        apply_proposal(repo, '{"changes":' + raw + '}')
    except (ValueError, TypeError) as exc:
        return dict(row, status="rejected_operation", reason=str(exc))
    except OSError as exc:
        return dict(row, status="rejected_operation", reason=f"File operation failed ({type(exc).__name__}).")
    gate.git("add", "-A", cwd=repo)
    if not gate.git("diff", "--cached", "--name-only", "--", "*.py", cwd=repo):
        return dict(row, status="no_python_change")
    utc = meta["utc"]
    message = (f"Decode literal operations from {name.upper()}\n\nOriginal-commit: {meta['commit']}\n"
               f"Original-answer-SHA256: {sha}\nOperations-SHA256: {digest(raw)}")
    commit_git(repo, utc, "commit", "-qm", message)
    row["candidate"] = product_tests(repo, workspace / "candidate-tests")
    if not row["candidate"]["ok"]:
        return dict(row, status="recovered_failed_tests")
    row["status"] = "recovered_verified"
    if merge_available:
        candidate = row["candidate"]["commit"]
        gate.git("checkout", "-q", "-B", "main", gate.FIX, cwd=repo)
        commit_git(repo, utc, "merge", "--no-ff", "--no-gpg-sign", "-qm", f"Integrate secondary recovery of {name.upper()}", candidate)
        gate.require(gate.git("show", "-s", "--format=%P", "HEAD", cwd=repo).split() == [gate.FIX, candidate]
                     and gate.git("rev-parse", "HEAD^{tree}", cwd=repo) == gate.git("rev-parse", candidate+"^{tree}", cwd=repo),
                     "The recovery merge does not preserve the tested candidate.")
        row["merge"] = product_tests(repo, workspace / "merge-tests", row["candidate"]["entry"])
        gate.require(row["merge"]["ok"], "The separate recovery merge failed its independent tests.")
    return row


def verify_bundle(path, selected):
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp) / "archived"
        gate.git("clone", "-qb", "main", path, repo)
        merge, candidate = selected["merge"]["commit"], selected["candidate"]["commit"]
        gate.require(gate.git("rev-parse", "HEAD", cwd=repo) == merge
                     and gate.git("show", "-s", "--format=%P", merge, cwd=repo).split() == [gate.FIX, candidate]
                     and gate.git("show", "-s", "--format=%P", candidate, cwd=repo) == gate.FIX
                     and gate.git("rev-parse", merge+"^{tree}", cwd=repo) == gate.git("rev-parse", candidate+"^{tree}", cwd=repo),
                     "The archived recovery bundle differs from the reproducible candidate and merge.")


def preview(root, name):
    """Independently recheck one frozen answer, using only temporary checkouts."""
    gate.require(name in RUNS, "Unknown recovery run.")
    with tempfile.TemporaryDirectory() as tmp:
        return inspect_run(root, name, Path(tmp) / name, True)


def verified_selection(root):
    """Recheck the full selection, including the case where no answer was selected."""
    report = complete(root, verify_only=True)
    return next((r for r in report["runs"] if r["run"] == report["selected"]), None)


def install_once(target, data):
    """Publish a complete file atomically, keeping existing evidence byte-for-byte."""
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        stage = Path(tmp) / "complete"
        stage.write_bytes(data)
        try:
            os.link(stage, target)
        except FileExistsError:
            gate.require(target.read_bytes() == data, f"Existing {target.name} differs. Original evidence preserved.")


def complete(root, verify_only=False, *, primary_rows=None):
    gate.require(primary_rows is None or verify_only, "Stored evidence needs independent primary replays.")
    evidence = root / "belege"
    pending = [name for name in RUNS if not (evidence / "vergleich" / name / "abnahme.json").is_file()]
    gate.require(not pending, "Completed primary evidence is still required for " + ", ".join(pending))
    target, archive = evidence / REPORT, evidence / BUNDLE
    gate.require(not verify_only or target.is_file(), "No completed recovery report to verify.")
    if target.exists():
        recorded = gate.json_object(target)
        if recorded.get("bundle"):
            gate.require(archive.is_file() and gate.sha(archive.read_bytes()) == recorded["bundle"]["sha256"],
                         "The archived recovery bundle is missing or its SHA-256 differs.")
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        rows = []
        selected = None
        for name in RUNS:
            if primary_rows is None:
                row = inspect_run(root, name, work / name, selected is None)
            else:
                row = inspect_run(root, name, work / name, selected is None, primary=primary_rows[name])
            rows.append(row)
            if "merge" in row:
                selected = row
        bundle = None
        new_bundle = None
        if selected:
            name = selected["run"]
            new_bundle = work / name / "merge-tests/stand.bundle"
            # Pack encodings can differ across Git versions while commit and tree identities are identical.
            source = archive if archive.exists() else new_bundle
            verify_bundle(source, selected)
            bundle = {"file": BUNDLE, "sha256": gate.sha(source.read_bytes()),
                      "candidate_commit": selected["candidate"]["commit"], "merge_commit": selected["merge"]["commit"]}
        else:
            gate.require(not archive.exists(), "A recovery bundle exists without a qualifying candidate.")
        report = {"format": "blackbox-proposal-recovery-v1", "assessed_count": len(rows),
                  "method": "Post-hoc replay of one literal changes array from a frozen client answer.",
                  "git_date_basis": "Recovery commits use the original run start time for reproducibility.",
                  "starting_commit": gate.FIX, "selection_order": list(RUNS),
                  "selected": selected["run"] if selected else None, "bundle": bundle, "runs": rows}
        data = (json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode()
        if target.exists() or verify_only:
            gate.require(target.read_bytes() == data, "Recomputed recovery record differs from the archived report.")
        else:
            if new_bundle and not archive.exists():
                install_once(archive, new_bundle.read_bytes())
            install_once(target, data)
        return report


def table(rows):
    print("BLACKBOX  /  Post-hoc proposal recovery")
    print("Run     Primary shipping  Decoder outcome")
    for row in rows:
        print(f"{row['run'].upper():<7} {row['original_shipping_passed']}/5               {row['status']}")
        for phase in ("candidate", "merge"):
            result = row.get(phase)
            if result and "labels" in result:
                load = result["workload"]
                labels = sum(c["ok"] for c in result["labels"].values())
                shipping = sum(c["ok"] for c in result["shipping"].values())
                print(f"  {phase:<10} {result['commit'][:12]}  labels {labels}/2"
                      f"  shipping {shipping}/5  bookings {load['actual_bookings']}/{load['expected_bookings']}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--run", choices=RUNS, help="preview one frozen run and its possible merge in temporary storage")
    group.add_argument("--verify", action="store_true", help="require and verify the existing report and bundle")
    parser.add_argument("--json", action="store_true", help="emit detailed evidence as JSON")
    args = parser.parse_args(argv)
    try:
        if args.run:
            row = preview(gate.ROOT, args.run)
            report = {"scope": "single-run preview", "runs": [row]}
        else:
            report = complete(gate.ROOT, verify_only=args.verify)
        if args.json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        else:
            table(report["runs"])
            if args.run:
                print("Single-run preview. The full report includes all twelve frozen answers.")
            else:
                print(f"Assessed {report['assessed_count']} frozen answers. Selected {report['selected'] or 'none'}.")
                print(f"Evidence: belege/{REPORT}")
        return 0
    except (OSError, TypeError, KeyError, AttributeError, ValueError, subprocess.SubprocessError) as exc:
        if args.json:
            print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        else:
            print(f"Recovery unavailable: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
