"""Seal or verify the finished portable series and its observed decisions."""
import argparse
import json
from pathlib import Path

if __package__:
    from . import aktenserie_nachweis as evidence
else:
    import aktenserie_nachweis as evidence

frozen = evidence.frozen
CODE = ("aktenserie_aufnehmen.py","aktenserie_pruefen.py","aktenserie_nachweis.py","aktenserie_index.py","test_aktenserie.py")
RESULT = "decisions.json"
INDEX = "series-index.json"


def decisions(root):
    report=evidence.scan(root)
    frozen.require(not report["errors"] and not report["missing_cases"],"Series incomplete: "+str(report["errors"]+report["missing_cases"]))
    observed=[]
    for row in report["cases"]:
        observed.append({
            "case":row["id"],"split":row["split"],"condition":row["condition"],
            "original":{"status":row["original"]["status"],"tree":row["original"]["tree"],
                        "checks":{k:v["ok"] for k,v in row["original"]["tests"].items()}},
            "recovery":{"status":row["recovery"]["status"],"tree":row["recovery"].get("tree"),
                        "checks":{k:v["ok"] for k,v in row["recovery"]["tests"].items()}},
            "reviewer_received":row["evidence"]["reviewer_copy"],
            "memory_matches":len(row["context"]["sources"]),
            "decisions":row["decisions"],"trace":row["files"]["trace.json"]})
    return {"dataset":report["dataset"],"cases_recorded":len(observed),
            "model_decisions":sum(len(row["decisions"]) for row in observed),
            "scope":"Four tickets, two operation families on one existing product, one operator, a developer and a separate reviewer process. The diagnostic selection retrieves an actual previously executed probe.",
            "cases":observed}


def inventory(root):
    data=root/"neue_akten"
    files = [p for p in data.rglob("*") if p.is_file() and p.name not in {INDEX,".DS_Store"}]
    files += [root/"pruefstand"/n for n in CODE]
    return {str(p.relative_to(root)):frozen.digest(p.read_bytes()) for p in sorted(files)}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seal",action="store_true",help="write a new closing index in a fresh series")
    args=parser.parse_args()
    data=frozen.ROOT/"neue_akten"
    summary=frozen.dump(decisions(frozen.ROOT))
    if args.seal:
        with (data/RESULT).open("xb") as stream:
            stream.write(summary)
        with (data/INDEX).open("xb") as stream:
            stream.write(frozen.dump(inventory(frozen.ROOT)))
    frozen.require((data/RESULT).read_bytes()==summary,"Decision summary differs from replay.")
    record=frozen.read(data/INDEX)
    frozen.require(record==inventory(frozen.ROOT),"Portable series file list or file bytes differ.")
    result=json.loads(summary)
    print(f'{result["cases_recorded"]} cases, {result["model_decisions"]} observed model decisions, {len(record)} indexed files.')


if __name__=="__main__":
    main()
