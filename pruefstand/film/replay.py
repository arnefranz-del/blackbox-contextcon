"""Read-only English terminal excerpt. Run the independent suite on both frozen commits."""
from pathlib import Path
import json
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from pruefstand.abnehmen import abnahme


def main():
    for label, name in (("MEKO", "r1"), ("CONTROL", "c1")):
        source = ROOT / "belege" / "vergleich" / name
        saved = json.loads((source / "abnahme.json").read_text())
        print(f"{name.upper()}  {label}  /  commit {saved['commit'][:8]}", flush=True)
        print("    Running five independent shipping tests...", flush=True)
        fresh = abnahme(source, saved["einstieg"])
        for key in ("abnahme_sha256", "fixture_sha256", "commit"):
            if fresh[key] != saved[key]:
                raise RuntimeError(f"{name}: {key} differs from the archived run")
        tests = fresh["tests"]
        if any(test["ok"] != saved["tests"][key]["ok"] for key, test in tests.items()):
            raise RuntimeError(f"{name}: shipping results differ from the archived run")
        passed = sum(test["ok"] for test in tests.values())
        statuses = "   ".join(key + (" +" if test["ok"] else " -") for key, test in tests.items())
        print(f"    {statuses}\n    {passed} / {len(tests)} passed\n", flush=True)
    print("Both results match the archived verdicts.", flush=True)


if __name__ == "__main__":
    main()
