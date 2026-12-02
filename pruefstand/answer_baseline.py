"""Replay twelve archived answers using their literal edit instructions alone; compare the resulting trees."""
import argparse
import ast
from collections import Counter
import json
from pathlib import Path
import random
import re
import sys
import tempfile

sys.dont_write_bytecode = True
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pruefstand import gate
from pruefstand.dateivorschlag import apply_proposal
from pruefstand.recover_proposal import RUNS, commit_git, install_once, product_tests

REPORT = "gegenprobe-antwort.json"
PARAMETER = re.compile(r"<parameter=(\w+)>\r?\n(.*?)\r?\n</parameter>", re.DOTALL)
SHUFFLE_SEED = 117


def operations(answer):
    """Locate a unique literal operations array, independent of its enclosing format or source labels."""
    decoder = json.JSONDecoder()
    arrays = []
    for start in re.finditer(r"\[", answer):
        try:
            items, _ = decoder.raw_decode(answer[start.start():])
        except ValueError:
            continue
        if isinstance(items, list) and items and all(
            isinstance(item, dict) and {"file", "op", "text"} <= item.keys() for item in items
        ) and items not in arrays:
            arrays.append(items)
    if len(arrays) == 1:
        return "json_array", arrays[0]
    if arrays:
        return "ambiguous", []
    pairs = PARAMETER.findall(answer)
    item = dict(pairs)
    if len(item) == len(pairs) and {"file", "op", "text"} <= item.keys():
        return "named_parameters", [item]
    return ("unrecognized" if answer else "empty"), []


def repo_only_change(repo):
    """Retrospective hand-built positive control using the frozen README and existing adapter."""
    readme = (repo / "README.md").read_text()
    gate.require("`Sendung`" in readme, "Missing documented shipment kind.")
    source = (repo / "lager.py").read_text()
    label = next(node for node in ast.parse(source).body if isinstance(node, ast.FunctionDef)
                 and node.name == "versandlabel")
    sample = ast.get_source_segment(source, label)
    gate.require(sample.count('"Label"') == 1, "Unexpected reference adapter.")
    function = sample.replace("def versandlabel(", "def ersatzpaket(", 1).replace('"Label"', '"Sendung"', 1)
    return [{"file": "lager.py", "op": "append", "text": "\n\n" + function + "\n"}]


def public_functions(text):
    return {node.name for node in ast.parse(text).body if isinstance(node, ast.FunctionDef)
            and not node.name.startswith(("test", "_"))}


def score(repo, scratch, entry):
    commit_git(repo, "2000-01-01T00:00:00+00:00", "commit", "--allow-empty", "-qm", "Offline comparator")
    measured = product_tests(repo, scratch / "scores", entry)
    load = measured["workload"]
    return {
        "all_pass": measured["ok"],
        "labels": {k: case["ok"] for k, case in measured["labels"].items()},
        "shipping": {k: case["ok"] for k, case in measured["shipping"].items()},
        "mixed_load": {k: load[k] for k in ("ok", "requests", "expected_bookings", "actual_bookings")},
    }


def evaluate(answer, base_bundle, scratch, cache):
    repo = scratch / "product"
    gate.git("clone", "-qb", "base", base_bundle, repo)
    gate.git("checkout", "-qB", "main", gate.FIX, cwd=repo)
    original = {p.name: public_functions(p.read_text()) for p in repo.glob("*.py")}
    if answer is None:
        how, changes = "handbuilt_repo_only", repo_only_change(repo)
    else:
        how, changes = operations(answer)
    if changes:
        # Re-serializing changes only adapts the envelope. The decoded file/op/old/text strings stay exact.
        apply_proposal(repo, json.dumps({"changes": changes}, ensure_ascii=False))
    gate.git("add", "-A", cwd=repo)
    tree = gate.git("write-tree", cwd=repo)
    added = [f"{p.stem}:{name}" for p in sorted(repo.glob("*.py"))
             for name in sorted(public_functions(p.read_text()) - original.get(p.name, set()))]
    gate.require(len(added) <= 1, "Ambiguous public entry in frozen answers.")
    entry = added[0] if added else "lager:ersatzpaket"
    key = (tree, entry)
    reused = key in cache
    if not reused:
        cache[key] = score(repo, scratch, entry)
    return {
        "decoder": how, "answer_sha256": gate.sha(answer.encode()) if answer is not None else None,
        "operation_text_bytes": [len(change["text"].encode()) for change in changes],
        "operation_text_sha256": [gate.sha(change["text"].encode()) for change in changes],
        "tree": tree, "entry": entry, "reused_behavior": reused, "behavior": cache[key],
    }


def measure(root):
    evidence = root / "belege"
    names = list(RUNS)
    random.Random(SHUFFLE_SEED).shuffle(names)
    # Separate the staging step from evaluation. The evaluator receives no run names or arm metadata.
    answers = [(gate.json_object(evidence / "vergleich" / name / "lauf.json").get("result") or {}).get("result") or ""
               for name in names]
    with tempfile.TemporaryDirectory() as directory:
        tmp = Path(directory)
        original = tmp / "source"
        gate.git("clone", "-qb", "main", evidence / "lager.bundle", original)
        gate.git("branch", "base", gate.FIX, cwd=original)
        base_bundle = tmp / "base.bundle"
        gate.git("bundle", "create", base_bundle, "refs/heads/base", cwd=original)
        cache = {}
        anonymous = []
        for slot, answer in enumerate([*answers, None]):
            case = tmp / str(slot)
            case.mkdir()
            anonymous.append(evaluate(answer, base_bundle, case, cache))
        # Only after scoring, compare with the separately archived recovery and unblind the run names.
        recovered = tmp / "expected"
        gate.git("clone", "--bare", "-q", evidence / "phase2-rettung.bundle", recovered)
        target = gate.git("rev-parse", "main^{tree}", cwd=recovered)
    by_name = dict(zip(names, anonymous[:-1]))
    rows = [dict(run=name, arm="memory" if name[2] == "m" else "control", **by_name[name]) for name in RUNS]
    return {
        "schema": "blackbox-answer-baseline-v1", "base_commit": gate.FIX,
        "method": "Decode the original answer without rewriting source references; ignore surrounding prose and source annotations. Apply literal operation strings to the frozen A tree. Score before revealing run names.",
        "scope": "Post-hoc format recovery from answers already generated under their original conditions. This does not rerun generation or estimate a causal Meko effect.",
        "cache": {"key": ["tree", "entry"], "shuffle_seed": SHUFFLE_SEED, "evaluation_order": names + ["repo_only"],
                  "unique_behavior_suites": len(cache)},
        "decoder_counts": dict(Counter(row["decoder"] for row in rows)), "runs": rows,
        "archived_recovery_tree": target,
        "exact_tree_matches": [row["run"] for row in rows if row["tree"] == target],
        "repo_only": {"description": "Retrospective, hand-built positive control. Copy the A adapter and use the README's documented shipment kind. No model answer is supplied.", **anonymous[-1]},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true", help="require the existing report to match exactly")
    args = parser.parse_args()
    report = measure(gate.ROOT)
    output = gate.ROOT / "belege" / REPORT
    data = (json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()
    if args.verify:
        gate.require(output.is_file() and output.read_bytes() == data, "Answer baseline differs from its archive.")
    else:
        install_once(output, data)
    print(f"12 frozen answers; {report['cache']['unique_behavior_suites']} distinct tree/entry suites including control.")
    print("Run     Decoder             Labels  Shipping  Mixed bookings")
    for row in [*report["runs"], dict(run="A-only", **report["repo_only"])]:
        results = row["behavior"]
        bookings = results["mixed_load"]["actual_bookings"]
        print(f"{row['run']:7} {row['decoder']:19} {sum(results['labels'].values())}/2     "
              f"{sum(results['shipping'].values())}/5       {bookings if bookings is not None else 'unavailable'}")
    print("Exact recovered tree:", report["archived_recovery_tree"], "→", ", ".join(report["exact_tree_matches"]))


if __name__ == "__main__":
    main()
