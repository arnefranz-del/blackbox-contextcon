"""Bestätigten A-Befund einmal speichern und die zurückgelesene ID dokumentieren."""
from datetime import datetime, timezone
import json
from uuid import uuid4

from meko import Meko, objects, ROOT, PACK

SOURCE = "BB-LABEL-001"
COMMIT = "395616048023723182c4fe9844116cf7889a9116"
RULE = (
    "BB-LABEL-001, Regelversion 1. Synthetische Versandstation: Nach dem Druck verlor "
    "die Verbindung die Antwort. Der Retry druckte zuvor ein zweites Label, weil die "
    "Anwendung bei jedem Versuch eine neue Referenz vergab. Projektentscheidung: Für "
    "dieselbe beabsichtigte Aktion bleibt die Vorgangsnummer auch bei Wiederholungen "
    "gleich. Bewusst getrennte Aktionen einer Bestellung erhalten eigene Vorgangsnummern. "
    "Der Versanddienst prüft die Referenz am Seiteneffekt; der Schlüssel umfasst Buchungsart, "
    "Bestellung und Vorgang. Bestätigter Geltungsbereich: Labeldruck innerhalb der Lebensdauer "
    "desselben simulierten Geräts. Herkunft: Codex, Funktion versandlabel, A1 rot auf "
    f"286302412214db5f955e5c45a594177b47c8a805 (zwei Labels), grün auf {COMMIT} "
    "(ein Label); zwei absichtliche Druckaufträge erzeugen zwei Labels."
)


def matches(meko, conversation):
    page = 1
    result = []
    while True:
        data = meko.call("memory_get_all", conversation_id=conversation, page=page, page_size=100)["result"]
        result.extend(v for v in data["memories"] if SOURCE in json.dumps(v))
        if page >= data["total_pages"]:
            return result
        page += 1


def main():
    proof_path = ROOT / "belege/meko-regel.json"
    if proof_path.exists():
        raise SystemExit("Use a separate working copy and move the existing source receipt before creating a new one.")
    with Meko() as meko:
        conversation = meko.call("conversation_create", agent_id="codex-blackbox",
                                 session_id=str(uuid4()), title="BLACKBOX synthetic source")
        cid = next(row.get("conversation_id") or row.get("id") for row in objects(conversation)
                   if row.get("conversation_id") or row.get("id"))
        entries = matches(meko, cid)
        if not entries:
            meko.call("memory_add", conversation_id=cid, agent_id="codex-blackbox", text=RULE,
                      metadata=json.dumps({"source_id": SOURCE, "rule_version": 1, "commit": COMMIT}))
            entries = matches(meko, cid)
        if len(entries) != 1 or not any(RULE in o.values() for o in objects(entries)):
            raise RuntimeError("Gespeicherter Inhalt oder Anzahl weicht ab.")
        entry = entries[0]
        key = entry.get("id") or entry.get("memory_id")
        if not key:
            raise RuntimeError(f"ID fehlt; verfügbare Felder: {list(entry)}")
        proof = {"utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "agent": "Codex",
                 "tool": "memory_add", "verified_by": "memory_get_all", "datapack_id": PACK,
                 "memory_id": key, "source_id": SOURCE, "rule_version": 1, "commit": COMMIT, "text": RULE}
        if not proof_path.exists():
            proof_path.write_text(json.dumps(proof, ensure_ascii=False, indent=2) + "\n")
        elif json.loads(proof_path.read_text())["memory_id"] != key:
            raise RuntimeError("Vorhandener Beleg gehört zu einer anderen ID.")
        print("Verifiziert:", SOURCE, key)


if __name__ == "__main__":
    main()
