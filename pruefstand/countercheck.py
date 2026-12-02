"""Independent diagnostic contrasts on the frozen experiment. Prints JSON, never edits a run."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pruefstand.gate import ROOT, git
from pruefstand.recover_proposal import RUNS
from pruefstand.workload import check_workload


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def frozen_tree(bundle, commit):
    with tempfile.TemporaryDirectory() as repo:
        git("clone", "--quiet", "--bare", bundle, repo)
        if git("rev-parse", "refs/heads/main", cwd=repo) != commit:
            raise ValueError("Archived commit differs from the bundle")
        return git("rev-parse", commit + "^{tree}", cwd=repo)


def compare(root):
    evidence = root / "belege"
    trials = {}
    archived = {row["run"]: row for row in read(evidence / "phase2-ergebnis.json")["runs"]}
    for name in ("r1", "c1", *RUNS):
        folder = evidence / "vergleich" / name
        meta = read(folder / "lauf.json")
        acceptance = read(folder / "abnahme.json")
        original = archived[name]
        if meta["commit"] != acceptance["commit"] or original["commit"] != meta["commit"]:
            raise ValueError("Entry point belongs to a different commit")
        raw = meta["result"].get("result") or ""
        probe = check_workload(folder, acceptance["einstieg"], count_only=True)
        if not probe["completed"] and probe["reason"] not in ("TypeError", "AttributeError"):
            raise ValueError("Count probe could not evaluate " + name + ": " + probe["reason"])
        trials[name] = {"commit": meta["commit"], "tree": frozen_tree(folder / "stand.bundle", meta["commit"]),
                        "b1_pass": acceptance["tests"]["B1"]["ok"],
                        "all_behavior_pass": all(x["ok"] for x in (*original["labels"].values(),
                                                                   *original["shipping"].values())) and original["workload"]["ok"],
                        "answer_sha256": hashlib.sha256(raw.encode()).hexdigest(), "probe": probe}
    pairs = []
    for i in (1, 2, 3):
        left, right = (trials[f"p{series}c{i}"] for series in (2, 3))
        pairs.append({"pair": i, "same_answer": left["answer_sha256"] == right["answer_sha256"],
                      "same_tree": left["tree"] == right["tree"]})
    cases = [name for name in RUNS if trials[name]["probe"].get("count_pass")]
    misses = [name for name in cases if not trials[name]["probe"]["shipping_pass"]]
    agreements = sum(row["b1_pass"] == row["all_behavior_pass"] for row in trials.values())
    return {"runs": trials, "control_pairs": pairs, "b1_behavior_agreement": agreements,
            "phase2_count_pass": cases, "wrong_shipping_kind_or_order": misses}


if __name__ == "__main__":
    print(json.dumps(compare(ROOT), ensure_ascii=False, indent=2))
