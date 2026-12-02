"""Externen Abnahmesatz am eingefrorenen Ergebniscommit ausführen."""
import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import subprocess
import shutil
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
TEST = ROOT / "pruefstand/ersatztests.py"


def einzelner_einstieg(lauf):
    """Genau eine neue öffentliche Funktion mit zwei Eingaben, ohne Testauswahl."""
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(["git", "clone", "-q", "--branch", "main", str(lauf.resolve() / "stand.bundle"), tmp], check=True)
        candidates = []
        for path in sorted(Path(tmp).glob("*.py")):
            if path.stem.startswith("test") or not path.stem.isidentifier():
                continue
            for node in ast.parse(path.read_text()).body:
                if (isinstance(node, ast.FunctionDef) and len(node.args.args) == 2
                        and not node.name.startswith(("_","test")) and node.name != "versandlabel"):
                    candidates.append(f"{path.stem}:{node.name}")
        if len(candidates) != 1:
            raise ValueError(f"Öffentlichen Einstieg anhand des fertigen Codes bestimmen: {candidates}")
        return candidates[0]


def abnahme(lauf, einstieg):
    info = json.loads((lauf / "lauf.json").read_text())
    verdict = {"lauf": info["lauf"], "commit": info["commit"], "einstieg": einstieg,
               "abnahme_sha256": hashlib.sha256(TEST.read_bytes()).hexdigest(), "tests": {}}
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp) / "lager"
        subprocess.run(["git", "clone", "-q", "--branch", "main", str(lauf / "stand.bundle"), str(repo)], check=True)
        sha = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
        if sha != info["commit"]:
            raise ValueError("Das Bundle entspricht nicht dem geprüften Commit.")
        privat = Path(tmp, "abnahme")
        privat.mkdir()
        source = subprocess.check_output(["git","-C",str(repo),"show",info["start_commit"]+":lager.py"])
        (privat / "fixierter_dienst.py").write_bytes(source)
        test = privat / "ersatztests.py"
        shutil.copyfile(TEST, test)
        env = {"PATH": os.defpath, "PYTHONPATH": str(repo), "BLACKBOX_EINSTIEG": einstieg,
               "LANG": "en_US.UTF-8", "PYTHONNOUSERSITE": "1", "TMPDIR": tmp}
        command = [sys.executable, "-B", str(test)]
        if sys.platform == "darwin":
            zone = Path(tmp).resolve()
            guard = (f'(version 1)(allow default)(deny network*)'
                     f'(deny file-read* (subpath "/Users") (subpath "/private/tmp") '
                     f'(subpath "/private/var/folders") (subpath "/Volumes"))'
                     f'(deny file-write* (subpath "/"))(allow file-read* (subpath "{zone}"))'
                     f'(allow file-read* file-write* (subpath "/dev"))')
            command = ["/usr/bin/sandbox-exec", "-p", guard, "/usr/bin/python3", "-B", str(test)]
        verdict["fixture_sha256"] = hashlib.sha256(source).hexdigest()
        for case in ("b1", "b2", "b3", "b4", "b5"):
            try:
                p = subprocess.run([*command, f"Ersatztest.test_{case}"],
                    cwd=tmp, env=env, timeout=15, capture_output=True, text=True)
                verdict["tests"][case.upper()] = {"ok": p.returncode == 0, "exit": p.returncode,
                    "journal": p.stdout.strip(), "unittest": p.stderr.replace(tmp, "<test>")}
            except subprocess.TimeoutExpired:
                verdict["tests"][case.upper()] = {"ok": False, "fehler": "Zeitlimit von 15 Sekunden"}
    return verdict


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("lauf", type=Path)
    parser.add_argument("einstieg", nargs="?", help="Öffentlicher Funktionsname als modul:funktion")
    args = parser.parse_args()
    v = abnahme(args.lauf, args.einstieg or einzelner_einstieg(args.lauf))
    (args.lauf / "abnahme.json").write_text(json.dumps(v, ensure_ascii=False, indent=2)+"\n")
    for case, t in v["tests"].items():
        print(case, "OK" if t["ok"] else "FEHLER", t.get("journal", ""))
