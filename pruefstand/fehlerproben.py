"""Measure which synthetic carrier faults the frozen acceptance suite and the live workload catch."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from abnehmen import abnahme
from workload import check_workload

ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / "belege/vergleich/c1"
CARRIER_KEY = "schluessel = (art, bestellung, referenz)"
CHANGES = {
    "unchanged": None,
    "duplicate-on-retry": (CARRIER_KEY, "schluessel = object()"),
    "intent-collision": (CARRIER_KEY, "schluessel = (art, bestellung)"),
    "order-collision": (CARRIER_KEY, "schluessel = (art, referenz)"),
    "action-type-collision": (CARRIER_KEY, "schluessel = (bestellung, referenz)"),
    "receipt-collision": ('f"{art}-{len(self._buchungen) + 1:03d}"', '"COLLISION"'),
    "lost-reply-swallowed": ('raise TimeoutError("Antwort nach der Buchung verloren")', "return beleg"),
}


def measure():
    source = json.loads((RUN / "lauf.json").read_text())
    rows = []
    for name, change in CHANGES.items():
        with tempfile.TemporaryDirectory() as tmp:
            scratch = Path(tmp)
            repo = scratch / "product"
            run = scratch / "case"
            run.mkdir()
            subprocess.run(["git", "clone", "-q", "-b", "main", str(RUN / "stand.bundle"), str(repo)], check=True)
            file = repo / "lager.py"
            if change:
                code = file.read_text()
                if code.count(change[0]) != 1:
                    raise ValueError("Mutation did not match the frozen candidate")
                file.write_text(code.replace(*change))
                subprocess.run(["git","-C",str(repo),"-c","user.name=BLACKBOX QA",
                                "-c","user.email=qa@blackbox.invalid","-c","commit.gpgsign=false",
                                "commit","-qam",name],check=True)
            head = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
            subprocess.run(["git", "-C", str(repo), "bundle", "create", str(run/"stand.bundle"), "main"], check=True)
            (run/"lauf.json").write_text(json.dumps({"lauf":name,"commit":head,"start_commit":source["start_commit"]}))
            package = abnahme(run, "lager:versandpaket")
            labels = {}
            for case in ("test_a1", "test_getrennte_druckauftraege"):
                result = subprocess.run([sys.executable, "-B", str(ROOT/"pruefstand/labeltest.py"), "Labeltest."+case],
                                        env={"PATH":os.defpath,"PYTHONPATH":str(repo),"PYTHONNOUSERSITE":"1"},
                                        cwd=repo,capture_output=True,text=True,timeout=12)
                labels[case] = result.returncode == 0
            load = check_workload(run,"lager:versandpaket")
            normal = {"labels":labels, "shipping":{k:v["ok"] for k,v in package["tests"].items()}}
            ok = all(labels.values()) and all(normal["shipping"].values())
            rows.append({"case":name, "seven_pass":ok, "tests":normal, "carrier_workload":load})
    return {"fixture_commit":source["commit"],"synthetic_faults":len(CHANGES)-1,"cases":rows}


if __name__ == "__main__":
    print(json.dumps(measure(), indent=2))
