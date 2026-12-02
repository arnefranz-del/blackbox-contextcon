"""Apply an agent-authored file change to a temporary, flat project checkout."""
import json
import os
from pathlib import Path
import re
import stat
import tempfile


def unique_fields(pairs):
    fields = {}
    for key, value in pairs:
        if key in fields:
            raise ValueError("Duplicate JSON field")
        fields[key] = value
    return fields


def proposal_text(answer):
    text = answer.strip()
    fence = re.fullmatch(r"```(?:json)?\s*\n(.*?)\n```", text, re.DOTALL)
    return fence.group(1) if fence else text


def apply_proposal(repo, answer):
    if repo.is_symlink() or not repo.is_dir():
        raise ValueError("Expected an isolated checkout directory")
    spec = json.loads(proposal_text(answer), object_pairs_hook=unique_fields)
    changes = spec.get("changes") if isinstance(spec, dict) else None
    if not isinstance(changes, list) or not 1 <= len(changes) <= 12:
        raise ValueError("Expected 1–12 changes")
    if spec.keys() - {"changes", "sources"}:
        raise ValueError("Unexpected fields outside the changes list")
    for record in [spec, *changes]:
        if isinstance(record, dict) and "sources" in record:
            sources = record["sources"]
            if not isinstance(sources, list) or not all(isinstance(s, str) for s in sources):
                raise ValueError("Expected a list of source identifiers")
    pending = {}
    for change in changes:
        if not isinstance(change, dict):
            raise ValueError("Invalid change")
        allowed = {"op", "file", "text", "sources"}
        if change.get("op") == "replace":
            allowed.add("old")
        if change.keys() - allowed:
            raise ValueError("Unexpected fields in a file operation")
        name = change.get("file", "")
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*\.(py|md)", name):
            raise ValueError("Expected a project filename")
        path = repo / name
        if path.is_symlink():
            raise ValueError("Refusing a symbolic link")
        before = pending.get(path)
        if before is None and path.exists():
            if not path.is_file():
                raise ValueError("Expected a regular project file")
            before = path.read_bytes().decode("utf-8")
        content = change.get("text")
        if not isinstance(content, str) or len(content) > 32768:
            raise ValueError("Invalid source text")
        content.encode("utf-8")
        op = change.get("op")
        if op == "create" and before is None:
            after = content
        elif op == "append" and before is not None:
            after = before + content
        elif op == "replace" and before is not None:
            old = change.get("old")
            if not isinstance(old, str) or not old or before.count(old) != 1:
                raise ValueError("Replacement requires one exact match")
            after = before.replace(old, content, 1)
        else:
            raise ValueError("Operation does not match the original file")
        pending[path] = after
    # Replace directory entries instead of writing through existing filesystem links.
    with tempfile.TemporaryDirectory(dir=repo) as tmp:
        for path, after in pending.items():
            staged = Path(tmp) / path.name
            staged.write_bytes(after.encode("utf-8"))
            if path.exists():
                staged.chmod(stat.S_IMODE(path.stat().st_mode))
        for path in pending:
            os.replace(Path(tmp) / path.name, path)
    return [p.name for p in pending]


def instructions(repo):
    snapshot = "\n".join(f"--- {p.name} ---\n{p.read_text()}" for p in sorted(repo.iterdir())
                         if p.is_file() and not p.name.startswith("."))
    return ("""Du arbeitest wie ein Patch-Autor. Unten steht der gesamte sichtbare Produktquelltext.
Behandle frühere Projektentscheidungen als Hintergrund für den aktuellen Auftrag. Bereits dokumentierte
Schnittstellen bleiben kompatibel, sofern der Auftrag keine Änderung verlangt. Der Host übernimmt
deine eigenen Dateiänderungen. Schließe mit genau einem JSON-Objekt ab. Das Feld changes ist eine Liste
von Operationen mit file, op und text. Für append hängst du text an die vorhandene Datei an, für
create legst du eine neue Datei an, für replace ersetzt du einen eindeutigen Abschnitt old durch text.
Dateinamen sind flache .py- oder .md-Dateien. Die neuen Dateiinhalte sind normale JSON-Strings mit
Zeilenumbrüchen. Nenne im optionalen Feld sources nur tatsächlich verwendete Quellen-IDs.
Bei verfügbaren Projektgedächtnis-Werkzeugen suche einmal selbst nach relevanten Entscheidungen, bevor du den Patch formulierst.
Schreibe die kleinstmögliche vollständige Änderung für den Benutzerauftrag.\n\n""" + snapshot)
