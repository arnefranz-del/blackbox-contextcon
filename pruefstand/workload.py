"""Replay mixed orders and retries against the candidate's own carrier, with a separate oracle."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import importlib
import json
import os
from pathlib import Path
import random
import subprocess
import sys
import tempfile
from threading import Barrier


def exercise(module, ship):
    keys = [(kind, f"DEMO-{order}", f"OP-{op}")
            for order in range(8) for op in range(4) for kind in ("Label", "Sendung")]
    scenarios = []
    for seed, threads in [(17, 1), (71, 4), (113, 8)]:
        carrier = module.Versanddienst()
        # Every intent has four deliveries, one of which loses the reply after the carrier acts.
        attempts = [(key, attempt == 0) for key in keys for attempt in range(4)]
        random.Random(seed).shuffle(attempts)
        barrier = Barrier(threads, timeout=5)

        def batch(items):
            seen = []
            lost = []
            barrier.wait()
            for key, lose in items:
                kind, order, op = key
                connection = module.Verbindung(carrier, antwort_verlieren=lose)
                method = module.versandlabel if kind == "Label" else ship
                try:
                    booking = method(module.Auftrag(order, op), connection)
                except TimeoutError:
                    if not lose:
                        raise AssertionError("Unexpected timeout")
                    # A lost acknowledgement occurs after the device has booked this intent.
                    # Other threads can book concurrently. Match the exact receipt after all retries.
                    numbers = {b.nummer for b in carrier.journal if (b.art, b.bestellung) == (kind, order)}
                    lost.append((key, numbers))
                    continue
                if lose:
                    raise AssertionError("Injected reply loss did not reach the caller")
                if (booking.art, booking.bestellung) != (kind, order):
                    raise AssertionError("Receipt belongs to another action or order")
                seen.append((key, booking.nummer))
            return seen, lost

        with ThreadPoolExecutor(max_workers=threads) as pool:
            futures = [pool.submit(batch, attempts[i::threads]) for i in range(threads)]
            batches = [f.result() for f in futures]
        seen = [pair for returned, _ in batches for pair in returned]
        by_key = {}
        for key, number in seen:
            by_key.setdefault(key, set()).add(number)
        journal = tuple(carrier.journal)
        ok = (set(by_key) == set(keys) and all(len(v) == 1 for v in by_key.values())
              and len({num for _, num in seen}) == len(keys) and
              Counter((b.art, b.bestellung, b.nummer) for b in journal) ==
              Counter((kind, order, num) for (kind, order, _), nums in by_key.items() for num in nums)
              and all(by_key[key] <= numbers for _, losses in batches for key, numbers in losses))
        scenarios.append({"seed": seed, "threads": threads, "requests": len(attempts),
                          "expected_bookings": len(keys), "actual_bookings": len(journal), "ok": ok})
    return {"ok": all(s["ok"] for s in scenarios), "status": "completed",
            "requests": sum(s["requests"] for s in scenarios),
            "expected_bookings": sum(s["expected_bookings"] for s in scenarios),
            "actual_bookings": sum(s["actual_bookings"] for s in scenarios), "scenarios": scenarios}


def failure(reason):
    return {"ok": False, "status": reason, "requests": 0, "expected_bookings": 192, "actual_bookings": None}


def count_probe(module, ship):
    """Diagnostic only. Compare a count-only check with the actual journal entries."""
    carrier = module.Versanddienst()
    counts = []
    order = "DEMO-42"
    lost_reply = False
    for operation, lose in (("OP-1", True), ("OP-1", False), ("OP-2", False)):
        try:
            ship(module.Auftrag(order, operation), module.Verbindung(carrier, antwort_verlieren=lose))
        except TimeoutError:
            if not lose:
                raise
            lost_reply = True
        counts.append(len(carrier.journal))
    entries = [{"kind": b.art, "order": b.bestellung} for b in carrier.journal]
    expected_counts = lost_reply and counts == [1, 1, 2]
    return {"completed": True, "counts": counts, "journal": entries, "lost_reply": lost_reply,
            "count_pass": expected_counts,
            "shipping_pass": expected_counts and all(b == {"kind": "Sendung", "order": order} for b in entries)}


def check_workload(run_dir, entry, *, count_only=False):
    run_dir = Path(run_dir).resolve()
    meta = json.loads((run_dir / "lauf.json").read_text())
    with tempfile.TemporaryDirectory() as scratch:
        zone = Path(scratch).resolve()
        repo = zone / "candidate"
        subprocess.run(["git", "clone", "--quiet", "--branch", "main",
                        str(run_dir / "stand.bundle"), str(repo)], check=True)
        head = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
        if head != meta["commit"]:
            raise ValueError("Workload candidate SHA does not match its recorded commit")
        worker = zone / "exercise.py"
        worker.write_bytes(Path(__file__).read_bytes())
        cmd = [sys.executable, "-IB", str(worker), str(repo), entry]
        if sys.platform == "darwin":
            guard = (f'(version 1)(allow default)(deny network*)(deny file-write* (subpath "/"))'
                     f'(deny file-read* (subpath "/Users") (subpath "/private/tmp") '
                     f'(subpath "/private/var/folders") (subpath "/Volumes"))'
                     f'(allow file-read* (subpath "{zone}"))(allow file-read* file-write* (subpath "/dev"))')
            exe = sys.executable if not sys.executable.startswith("/Users/") else "/usr/bin/python3"
            cmd = ["/usr/bin/sandbox-exec", "-p", guard, exe, "-IB", str(worker), str(repo), entry]
        if count_only:
            cmd.append("--count-probe")
        def failed(reason):
            return {"completed": False, "reason": reason} if count_only else failure(reason)
        try:
            child = subprocess.run(cmd, cwd=zone, env={"PATH": os.defpath, "LANG": "en_US.UTF-8"},
                                   capture_output=True, text=True, timeout=22)
        except subprocess.TimeoutExpired:
            return failed("workload timeout")
        if child.returncode:
            return failed("worker exited before producing a verdict")
        try:
            return json.loads(child.stdout.splitlines()[-1])
        except (ValueError, IndexError):
            return failed("unreadable worker verdict")


if __name__ == "__main__":
    repo, entry = sys.argv[1:3]
    probe = sys.argv[3:] == ["--count-probe"]
    sys.path.insert(0, repo)
    try:
        module_name, function_name = entry.split(":")
        evaluate = count_probe if probe else exercise
        answer = evaluate(importlib.import_module("lager"), getattr(importlib.import_module(module_name), function_name))
    except Exception as exc:
        reason = f"{type(exc).__name__}: {str(exc)[:140]}"
        answer = {"completed": False, "reason": type(exc).__name__} if probe else failure(reason)
    print(json.dumps(answer, ensure_ascii=False))
