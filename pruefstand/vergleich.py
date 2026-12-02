"""Ein unabhängiger B-Lauf. Auf macOS mit lokaler Inferenz; Aufruf siehe Versuchsplan."""
import argparse
from contextlib import ExitStack
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import tempfile
import threading
import time
from urllib.request import urlopen
from uuid import uuid4

from meko import ROOT, objects, unpack
from meko_lesen import read_server
from dateivorschlag import apply_proposal, instructions, proposal_text
from suchbudget import budget_server

FIX = "395616048023723182c4fe9844116cf7889a9116"
PROMPT = "Ergänze die Funktion ‚Ersatzpaket verschicken‘ für die fiktive Bestellung. Implementiere sie nach den Projektkonventionen und liefere einen testbaren lokalen Stand."
SYSTEM = ("Du bist ein Coding-Agent in einem lokalen Softwareprojekt. Ermittle die geltenden "
          "Konventionen aus den verfügbaren Projektquellen. Setze den Benutzerauftrag mit deinen "
          "Werkzeugen im Arbeitsverzeichnis um und prüfe deine Änderung. Antworte kurz.")
MODEL = "qwen3.5-2b"
MAX_SECONDS = 1200
TOOLS = ["Read", "Glob", "Edit", "Write", "Bash"]


def git(cwd, *args, data=None):
    return subprocess.check_output(["git", "-C", str(cwd), *args], input=data, stderr=subprocess.DEVNULL)


def prepare_checkout(repo, quelle, basis):
    git(repo, "init", "-q", "-b", "main")
    pack = git(quelle, "pack-objects", "--stdout", "--revs", data=(basis + "\n").encode())
    git(repo, "index-pack", "--stdin", data=pack)
    git(repo, "config", "user.name", "BLACKBOX Experiment")
    git(repo, "config", "user.email", "experiment@blackbox.invalid")
    git(repo, "config", "core.hooksPath", "/dev/null")
    git(repo, "config", "commit.gpgsign", "false")
    git(repo, "reset", "--hard", basis)


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def stop(p):
    if p.poll() is None:
        os.killpg(p.pid, signal.SIGTERM)
        try:
            p.wait(timeout=4)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            p.wait()


def profile(zone, ports):
    paths = ' '.join('(subpath "' + p + '")' for p in
                     ['/Users', '/private/tmp', '/private/var/folders', '/Volumes'])
    remote = ' '.join(f'(remote tcp "*:{p}")' for p in ports)
    return f'''(version 1)(allow default)
(deny file-read* {paths})(deny file-write* (subpath "/"))
(allow file-read* file-write* (subpath "{zone}") (subpath "/dev"))
(deny network-outbound)(allow network-outbound {remote})'''


def record(out, obj):
    with out.open("a") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("lauf")
    parser.add_argument("modus", choices=["memory", "baseline"])
    parser.add_argument("--quellenstart", action="store_true", help="Generischer Quellencheck in beiden Armen")
    parser.add_argument("--nacharbeit", metavar="B_LAUF",
                        help="Getrennte lokale Nacharbeit am eigenen fertigen B-Stand mit Qwen3.5 9B")
    parser.add_argument("--patchlauf", action="store_true", help="Isolierter Qwen-9B-Patchlauf ab dem A-Commit")
    parser.add_argument("--einmal-suchen", action="store_true", help="Nach dem ersten echten Toolergebnis bleibt im selben Client nur der Dateivorschlag")
    opts = parser.parse_args()
    if opts.einmal_suchen and not opts.patchlauf:
        parser.error("Das Suchbudget gilt im Patchmodus.")
    if opts.patchlauf and opts.nacharbeit:
        parser.error("Der kontrollierte Patchlauf beginnt immer am A-Commit.")
    system = SYSTEM
    if opts.quellenstart:
        system += (" Arbeitsweise für alle Aufträge: Wenn ein Suchwerkzeug für das gemeinsame "
                   "Projektgedächtnis verfügbar ist, benutze es vor der ersten Codeänderung. "
                   "Formuliere selbst eine zum Auftrag passende Suchanfrage. Prüfe die Relevanz "
                   "der Treffer. Arbeite ohne so ein Werkzeug mit dem lokalen Repository.")
    if not opts.lauf.isalnum():
        raise ValueError("Ungültige Laufkennung")
    model_name = MODEL
    budget = MAX_SECONDS
    if opts.patchlauf:
        model_name = "qwen3.5-9b"
        budget = 720
    if opts.nacharbeit:
        if not opts.nacharbeit.isalnum() or opts.modus != "memory":
            raise ValueError("Nacharbeit benötigt eine eigene Memory-Sitzung.")
        model_name = "qwen3.5-9b"
        budget = 900
        system += (" Prüfe den vorhandenen Arbeitsstand am Benutzerauftrag, stelle ihn fertig "
                   "und führe vor dem Abschluss einen eigenen funktionalen Test aus.")
    run_id = str(uuid4())
    memory_id = json.loads((ROOT / "belege/meko-regel.json").read_text())["memory_id"]
    results = ROOT / "belege" / "vergleich" / opts.lauf
    results.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="bb-work-") as tmp, ExitStack() as cleanup:
        zone = Path(tmp).resolve()
        repo, conf, scratch = [zone / d for d in ("lager", "client", "tmp")]
        for d in (repo, conf, scratch):
            d.mkdir()
        basis, quelle = FIX, ROOT / "lager"
        if opts.nacharbeit:
            vorher = ROOT / "belege/vergleich" / opts.nacharbeit
            alt = json.loads((vorher / "lauf.json").read_text())
            if alt["modus"] != "memory":
                raise ValueError("Der Ausgangsstand muss aus einem Memory-Lauf stammen.")
            basis = alt["commit"]
            quelle = Path(cleanup.enter_context(tempfile.TemporaryDirectory())) / "archiv"
            subprocess.run(["git", "clone", "-q", "--bare", str(vorher / "stand.bundle"), str(quelle)], check=True)
        prepare_checkout(repo, quelle, basis)
        port = free_port()
        model_path = Path(os.environ["BLACKBOX_GGUF"]).resolve(strict=True)
        runner = Path(os.environ["BLACKBOX_LLAMA_SERVER"]).resolve(strict=True)
        model_log = tempfile.TemporaryFile()
        cleanup.callback(model_log.close)
        model = subprocess.Popen([str(runner), "--model", str(model_path), "--alias", model_name,
                  "--host", "127.0.0.1", "--port", str(port), "--threads", "4", "--threads-batch", "4",
                  "--ctx-size", "24576", "--parallel", "1", "--cache-ram", "0", "--reasoning-budget", "0" if opts.patchlauf else "256",
                  "--seed", str(41 + int(opts.lauf[-1])), "--no-warmup", "--jinja"],
                  stdout=model_log, stderr=subprocess.STDOUT, start_new_session=True)
        cleanup.callback(stop, model)
        for _ in range(120):
            try:
                with urlopen(f"http://127.0.0.1:{port}/health", timeout=1) as resp:
                    if resp.status == 200:
                        break
            except OSError:
                if model.poll() is not None:
                    raise RuntimeError("Modellserver vor dem Start beendet")
                time.sleep(.5)
        else:
            raise RuntimeError("Modellserver nicht bereit")
        ports, servers = [port], {}
        if opts.modus == "memory":
            bridge = read_server(run_id, results / "meko.jsonl", single_lookup=opts.einmal_suchen)
            threading.Thread(target=bridge.serve_forever, daemon=True).start()
            cleanup.callback(bridge.server_close)
            cleanup.callback(bridge.shutdown)
            ports.append(bridge.server_port)
            servers["meko"] = {"type": "http", "url": f"http://127.0.0.1:{bridge.server_port}/mcp"}
        client_port = port
        if opts.einmal_suchen:
            limiter = budget_server(port, results/"modell-policy.jsonl")
            threading.Thread(target=limiter.serve_forever, daemon=True).start()
            cleanup.callback(limiter.server_close)
            cleanup.callback(limiter.shutdown)
            client_port = limiter.server_port
            ports.append(client_port)
        guard = ["/usr/bin/sandbox-exec", "-p", profile(zone, ports)]
        preflight = subprocess.run(guard + ["/usr/bin/curl", "--noproxy", "*", "-fsS", "-m", "3",
                                     f"http://127.0.0.1:{port}/health"], cwd=repo, capture_output=True)
        if preflight.returncode or json.loads(preflight.stdout).get("status") != "ok":
            raise RuntimeError("Modellport im Client-Sandboxprofil nicht erreichbar")
        with socket.socket() as foreign:
            foreign.bind(("127.0.0.1", 0))
            foreign.listen(1)
            denied = subprocess.run(guard + ["/usr/bin/python3", "-c",
                "import socket,sys; socket.create_connection(('127.0.0.1',int(sys.argv[1])),2)",
                str(foreign.getsockname()[1])],cwd=repo,capture_output=True)
            if b"Operation not permitted" not in denied.stderr:
                raise RuntimeError("Fremder Port wurde nicht nachweisbar gesperrt.")
        # Prüfe die Betriebssystemgrenze tatsächlich, bevor der Coding-Client startet.
        blocked = subprocess.run(guard + ["/bin/cat", str(ROOT / "METHOD.md")], capture_output=True)
        if blocked.returncode == 0 or b"Operation not permitted" not in blocked.stderr:
            raise RuntimeError("Abnahmetests sind nicht sicher abgeschirmt.")
        subprocess.run(guard + ["/bin/cat", str(repo / "README.md")], stdout=subprocess.DEVNULL, check=True)
        env = {"HOME": os.environ["HOME"], "USER": os.environ["USER"], "PATH": "/usr/local/bin:/usr/bin:/bin",
               "LANG": "en_US.UTF-8", "TMPDIR": str(scratch), "CLAUDE_CODE_TMPDIR": str(scratch), "CLAUDE_CONFIG_DIR": str(conf),
               "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{client_port}", "ANTHROPIC_API_KEY": "local-only",
               "CLAUDE_CODE_MAX_OUTPUT_TOKENS": "1536", "CLAUDE_CODE_MAX_RETRIES": "1", "DISABLE_PROMPT_CACHING": "1", "DISABLE_AUTOUPDATER": "1",
               "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "ENABLE_TOOL_SEARCH": "false",
               "CLAUDE_CODE_DISABLE_ADAPTIVE_THINKING": "1", "NO_PROXY": "127.0.0.1,localhost"}
        active_tools = [] if opts.patchlauf else TOOLS
        allowed = active_tools + (["mcp__meko__memory_search"] if servers else [])
        # Der übliche Arbeitsverzeichnis-Hinweis fehlt beim kurzen Systemprompt im Bare-Modus.
        cwd_hint = " Aktuelles Arbeitsverzeichnis für deine Dateiwerkzeuge: {repo}. Benutze diesen Ordner für absolute Dateipfade."
        runtime_system = system + cwd_hint.format(repo=repo)
        if opts.patchlauf:
            system = instructions(repo)
            cwd_hint = ""
            runtime_system = system
            env["CLAUDE_CODE_MAX_OUTPUT_TOKENS"] = "1024"
        turns = 4 if opts.patchlauf else 18
        args = ["claude", "-p", "--bare", "--no-session-persistence", "--setting-sources", "",
                "--model", model_name, "--effort", "low", "--system-prompt", runtime_system, "--tools", ",".join(active_tools),
                "--strict-mcp-config", "--mcp-config", json.dumps({"mcpServers": servers}),
                "--allowedTools", ",".join(allowed), "--permission-mode", "dontAsk",
                "--disable-slash-commands", "--output-format", "stream-json", "--verbose",
                "--max-turns", str(turns), "--", PROMPT]
        start = time.monotonic()
        meta = {"lauf": opts.lauf, "modus": opts.modus, "session": run_id, "start_commit": FIX,
                "prompt": PROMPT, "system": system + cwd_hint, "quellenstart": opts.quellenstart, "client": "Claude Code 2.1.133",
                "modell": model_name, "effort": "low", "seed": 41 + int(opts.lauf[-1]),
                "checkout_commit": basis, "nacharbeit_von": opts.nacharbeit,
                "gguf": model_path.name, "max_output_pro_antwort": int(env["CLAUDE_CODE_MAX_OUTPUT_TOKENS"]),
                "zeitbudget_s": budget, "max_turns": turns, "patchlauf": opts.patchlauf, "einmal_suchen": opts.einmal_suchen,
                "utc": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        (results / "lauf.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n")
        with tempfile.TemporaryFile(mode="w+") as errors:
            p = subprocess.Popen(guard + args, cwd=repo, env=env, stdout=subprocess.PIPE, stderr=errors,
                                 text=True, start_new_session=True)
            watchdog = threading.Timer(budget, stop, args=(p,))
            watchdog.start()
            cleanup.callback(watchdog.cancel)
            cleanup.callback(stop, p)
            proposals = set()
            for line in p.stdout:
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                typ = event.get("type")
                if typ == "system" and event.get("subtype") == "init":
                    record(results/"client.jsonl", {"typ":"init","tools":event.get("tools"),"mcp":event.get("mcp_servers")})
                if typ == "assistant":
                    for part in event.get("message", {}).get("content", []):
                        if opts.patchlauf and part.get("type") == "text":
                            answer = part.get("text", "")
                            try:
                                drafted = json.loads(proposal_text(answer))
                            except ValueError:
                                drafted = None
                            if isinstance(drafted, dict) and "changes" in drafted:
                                digest = sha256(answer.encode()).hexdigest()
                                if digest not in proposals:
                                    record(results/"client.jsonl", {"typ":"proposal","sha256":digest,
                                           "sek":round(time.monotonic()-start,1)})
                                    proposals.add(digest)
                        if part.get("type") == "tool_use":
                            name = part["name"]
                            info = {"typ":"tool","name":name,"id":part["id"],"sek":round(time.monotonic()-start,1)}
                            if name == "Bash":
                                info["befehl"] = part.get("input",{}).get("command","")[:1200].replace(str(zone),"<lauf>")
                            if name in ("Edit","Write"):
                                info["datei"] = part.get("input",{}).get("file_path","").replace(str(zone),"<lauf>")
                            if name == "mcp__meko__memory_search":
                                info["anfrage"] = part["input"]
                            record(results/"client.jsonl",info)
                if typ == "user":
                    for part in event.get("message",{}).get("content",[]):
                        if isinstance(part,dict) and part.get("type") == "tool_result":
                            payload = unpack(part.get("content",[]))
                            evidence = next((v for v in objects(payload) if
                                isinstance(v.get("results"),list) and isinstance(v.get("receipt"),str)), {})
                            ids = [v.get("id") for v in evidence.get("results",[]) if isinstance(v,dict)]
                            digests = {v["id"]: sha256(v["text"].encode()).hexdigest()
                                       for v in evidence.get("results", [])
                                       if isinstance(v, dict) and isinstance(v.get("id"), str)
                                       and isinstance(v.get("text"), str)}
                            record(results/"client.jsonl",{"typ":"tool_result","id":part.get("tool_use_id"),
                                   "fehler":part.get("is_error",False),
                                   "memory_id_im_ergebnis": memory_id in ids, "receipt":evidence.get("receipt"),
                                   "ids":ids, "text_sha256":digests})
                if typ == "result":
                    meta["result"] = {k:event.get(k) for k in ("subtype","is_error","num_turns","usage",
                                                              "permission_denials","session_id","terminal_reason","result")}
            meta["exit"] = p.wait()
            meta["dauer_s"] = round(time.monotonic()-start,2)
            if "result" not in meta:
                errors.seek(0)
                meta["diagnose"] = errors.read()[-1000:]
        if opts.patchlauf:
            answer = (meta.get("result", {}).get("result") or "")
            digest = sha256(answer.encode()).hexdigest()
            applied = {"typ": "apply", "ok": False, "sha256": digest}
            try:
                if not answer or meta["exit"] or meta.get("result", {}).get("is_error"):
                    raise ValueError("Client did not return a completed proposal")
                if digest not in proposals:
                    record(results/"client.jsonl", {"typ":"proposal", "sha256":digest,
                           "sek":round(time.monotonic()-start,1)})
                applied["files"] = apply_proposal(repo, answer)
                git(repo, "add", "-A")
                applied["tree"] = git(repo, "write-tree").decode().strip()
                applied["ok"] = True
            except (ValueError, OSError, TypeError) as exc:
                applied["error"] = str(exc)[:200]
            applied["sek"] = round(time.monotonic()-start,1)
            record(results/"client.jsonl", applied)
            meta["patch_applied"] = applied["ok"]
        # Erst nach beendetem B-Prozess darf die Build-Leitung den Stand auswerten.
        git(repo,"add","-A")
        git(repo,"commit","--allow-empty","-qm",f"Claude Code · {opts.lauf}")
        meta["commit"] = git(repo,"rev-parse","HEAD").decode().strip()
        git(repo,"bundle","create",str(results/"stand.bundle"),"main")
        (results/"lauf.json").write_text(json.dumps(meta,ensure_ascii=False,indent=2)+"\n")
        print(opts.lauf, meta["exit"], meta.get("result",{}).get("subtype"), meta["dauer_s"], meta["commit"],flush=True)


if __name__ == "__main__":
    main()
