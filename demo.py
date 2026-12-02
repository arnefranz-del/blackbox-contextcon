"""Wiederholt die unabhängigen Versandtests und zeigt die aufgezeichneten Meko-Abrufe."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from pruefstand.abnehmen import abnahme
from pruefstand.nachweis import abrufe


ROOT = Path(__file__).resolve().parent
VORHER = "286302412214db5f955e5c45a594177b47c8a805"
NACHHER = "395616048023723182c4fe9844116cf7889a9116"


def prueflauf(commit, testname, *, doppeldruck_erwartet=False):
    with TemporaryDirectory() as pfad:
        quelle = ROOT / "lager"
        if not (quelle / ".git").exists():
            quelle = Path(pfad, "git")
            subprocess.run(["git", "clone", "--quiet", "--bare", str(ROOT / "belege/lager.bundle"),
                            str(quelle)], check=True)
        modul = subprocess.check_output(["git", "-C", str(quelle), "show", f"{commit}:lager.py"])
        Path(pfad, "lager.py").write_bytes(modul)
        test = subprocess.run(
            [sys.executable, "-B", str(ROOT / "pruefstand/labeltest.py"), f"Labeltest.{testname}"],
            cwd=pfad, env={**os.environ, "PYTHONPATH": pfad, "PYTHONOPTIMIZE": ""},
            capture_output=True, text=True,
        )
    print(test.stdout, end="")
    if doppeldruck_erwartet:
        if test.returncode == 1 and "2 != 1 : Doppeldruck beim Retry" in test.stderr:
            print("  ROT   Der Retry hat ein zweites Label gedruckt.")
            return
    elif test.returncode == 0:
        print("  GRÜN  Test bestanden.")
        return
    print(test.stderr, file=sys.stderr)
    raise SystemExit(f"Unerwartetes Testergebnis auf Stand {commit[:8]}.")


def main():
    print("BLACKBOX  /  Versandlager")
    print("Eine Bestellung, eine verlorene Antwort. Wie oft druckt das Lager?")
    print(f"\n1   Vor dem Fix  ·  {VORHER[:8]}")
    prueflauf(VORHER, "test_a1", doppeldruck_erwartet=True)
    print(f"\n2   Nach dem Fix  ·  {NACHHER[:8]}")
    prueflauf(NACHHER, "test_a1")
    print("\n3   Gleiche Bestellung, zwei gewollte Druckaufträge")
    prueflauf(NACHHER, "test_getrennte_druckauftraege")
    regel = json.loads((ROOT / "belege/meko-regel.json").read_text())
    print(f"\n4   Meko-Beleg aus dem aufgezeichneten Lauf · {regel['source_id']}")
    print(f"  Gespeichert von Codex    {regel['memory_id']}")
    print("  Regelversion 1           Derselbe Vorgang behält seine Referenz.")

    vergleich = ROOT / "belege/vergleich"
    print("\n5   Ersatzpaket · externe Abnahme jetzt erneut am jeweiligen Commit")
    print("  Lauf  Modus        B1 B2 B3 B4 B5   Meko-Treffer   Commit")
    for name in ("m1", "k1", "s1", "c1", "r1", "n1"):
        lauf = vergleich / name
        if not (lauf / "abnahme.json").is_file():
            continue
        saved = json.loads((lauf / "abnahme.json").read_text())
        live = abnahme(lauf, saved["einstieg"])
        if live["abnahme_sha256"] != saved["abnahme_sha256"]:
            raise SystemExit(f"{name}: Der Abnahmecode hat sich seit der Messung geändert.")
        if live["fixture_sha256"] != saved["fixture_sha256"]:
            raise SystemExit(f"{name}: Der simulierte Versanddienst weicht vom Original ab.")
        tests = tuple(live["tests"])
        if any(live["tests"][t]["ok"] != saved["tests"][t]["ok"] for t in tests):
            raise SystemExit(f"{name}: Aktueller Test weicht vom protokollierten Lauf ab.")
        meta = json.loads((lauf / "lauf.json").read_text())
        hits = abrufe(lauf, regel["memory_id"])
        mode = "Meko" if meta["modus"] == "memory" else "Kontrolle"
        status = " ".join("OK" if live["tests"][t]["ok"] else "--" for t in tests)
        kuerzel = {"m1": "P+", "k1": "P−", "s1": "F1"}.get(name, name.upper())
        print(f"  {kuerzel:<5} {mode:<10}  {status}   {len(hits):<13}  {live['commit'][:8]}")
        if hits and name == "r1":
            print(f"        B suchte: {hits[0]['query']}")
            print(f"        Empfangener Regeltext · SHA-256 {hits[0]['text_sha256'][:16]}")
    print("\n  P+/P− = Pilot. F1 = Lauffilter. C1/R1 = Vergleich. N1 = Nacharbeit.")
    print("  Meko-Treffer stammen aus den Client- und Dienstprotokollen.")
    integration = ROOT / "belege/integration.json"
    if integration.is_file():
        beleg = json.loads(integration.read_text())
        with TemporaryDirectory() as pfad:
            stand = Path(pfad)
            shutil.copyfile(ROOT / "belege/lager.bundle", stand / "stand.bundle")
            (stand / "lauf.json").write_text(json.dumps({
                "lauf": "integration", "start_commit": NACHHER, "commit": beleg["merge_commit"],
            }))
            live = abnahme(stand, beleg["einstieg"])
        if not all(t["ok"] for t in live["tests"].values()):
            raise SystemExit("Der integrierte Produktstand hat die Versandabnahme verfehlt.")
        print(f"\n6   Integrierter Produktstand aus {beleg['herkunft'].upper()} · {beleg['merge_commit'][:8]} · 5/5")
        for test, fall in (("B1", "Ein Retry"), ("B2", "Zwei gewollte Sendungen"), ("B3", "Zwei parallele Retries")):
            print(f"  {fall:<25} {live['tests'][test]['journal']}")


if __name__ == "__main__":
    main()
