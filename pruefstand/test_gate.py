"""Regression cases for the release decision; all altered records live in tempdirs."""

import io
import json
from contextlib import redirect_stdout
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
from uuid import UUID

import blackbox
from pruefstand import gate, release_record
from pruefstand import akten_wiederaufnehmen as trace_archive


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def write_log(path, rows):
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")


class GateTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.archive = self.root / "belege/vergleich"
        self.archive.mkdir(parents=True)
        self.original = gate.ROOT / "belege"
        shutil.copyfile(self.original / "meko-regel.json", self.root / "belege/meko-regel.json")
        self.rule = gate.rule_record(self.root)

    def clone_run(self, name, alias=None):
        run = self.archive / (alias or name)
        shutil.copytree(self.original / "vergleich" / name, run)
        return run

    def assert_invalid(self, run, reason):
        result = blackbox.review(self.root, run.name)
        self.assertEqual(result["decision"], "INVALID", result)
        self.assertIn(reason, result["reason"])

    def test_frozen_control_and_failed_memory_run(self):
        control = blackbox.review(gate.ROOT, "C1")
        self.assertEqual(control["decision"], "NO RECEIPT")
        self.assertEqual(control["proof"]["matched"], 0)
        self.assertEqual([len(c["journal"]) for c in control["shipping"].values()], [1, 2, 1, 2, 2])
        self.assertTrue(control["workload"]["ok"])
        failed = blackbox.review(gate.ROOT, "r1")
        self.assertEqual(failed["decision"], "BLOCK")
        self.assertEqual(failed["proof"]["before_change"], 1)
        self.assertEqual(failed["proof"]["boundary_kind"], "Edit")
        self.assertFalse(any(c["ok"] for c in {**failed["labels"], **failed["shipping"]}.values()))
        self.assertFalse(failed["workload"]["ok"])

    def test_original_incident_reproduces(self):
        report = gate.label_case_history(gate.ROOT)
        self.assertEqual(report["before"]["A1"]["journal"]["retry"], ["Label-001", "Label-002"])
        self.assertEqual(report["after"]["A1"]["journal"]["retry"], ["Label-001"])

    def test_missing_or_wrong_bundle(self):
        run = self.clone_run("r1")
        shutil.copyfile(self.original / "vergleich/c1/stand.bundle", run / "stand.bundle")
        self.assert_invalid(run, "HEAD differs")
        (run / "stand.bundle").unlink()
        self.assert_invalid(run, "Git could not verify")

    def test_missing_inputs(self):
        run = self.clone_run("r1")
        for file, reason in (("lauf.json", "Missing file"), ("abnahme.json", "Missing file"),
                             ("client.jsonl", "Missing client"), ("meko.jsonl", "service match")):
            with self.subTest(file=file):
                path = run / file
                backup = path.read_bytes()
                path.unlink()
                self.assert_invalid(run, reason)
                path.write_bytes(backup)

    def test_original_rule_tampering(self):
        run = self.clone_run("r1")
        write_json(self.root / "belege/meko-regel.json", dict(self.rule, text="modified decision"))
        self.assert_invalid(run, "original Meko rule differs")
        write_json(self.root / "belege/meko-regel.json", dict(self.rule, memory_id="another-record"))
        self.assert_invalid(run, "unexpected identity")

    def test_report_commit_test_and_fixture_binding(self):
        run = self.clone_run("c1")
        path = run / "abnahme.json"
        saved = gate.json_object(path)
        for field, reason in (("commit", "another run or commit"), ("abnahme_sha256", "test checksum"),
                              ("fixture_sha256", "fixture differs")):
            with self.subTest(field=field):
                write_json(path, dict(saved, **{field: "0" * 64}))
                self.assert_invalid(run, reason)

    def test_outcome_and_journal_are_replayed(self):
        run = self.clone_run("r1")
        path = run / "abnahme.json"
        for field, value in (("ok", True), ("journal", "Journal: Sendung-001")):
            with self.subTest(field=field):
                report = gate.json_object(self.original / "vergleich/r1/abnahme.json")
                report["tests"]["B1"][field] = value
                write_json(path, report)
                self.assert_invalid(run, "replay disagrees")

    def test_original_receipt_requires_both_logs_and_the_same_original_text(self):
        run = self.clone_run("r1")
        meta = gate.json_object(run / "lauf.json")
        client = run / "client.jsonl"
        service = run / "meko.jsonl"
        original_events, original_service = client.read_bytes(), service.read_bytes()
        for damage, reason in [
            ("bad_receipt", "service match"), ("changed_client_hash", "checksums differ"),
            ("changed_text_both_sides", "original Meko text"), ("foreign_session", "different session"),
            ("different_query", "query"), ("duplicate_service_receipt", "duplicated"),
            ("result_precedes_call", "out of order"), ("double_delivery", "duplicated"),
        ]:
            with self.subTest(damage=damage):
                client.write_bytes(original_events)
                service.write_bytes(original_service)
                events, records = gate.logs(client), gate.logs(service)
                response, hit = events[2], records[0]
                if damage == "bad_receipt":
                    response["receipt"] = "invented"
                elif damage == "changed_client_hash":
                    response["text_sha256"][self.rule["memory_id"]] = "0" * 64
                elif damage == "changed_text_both_sides":
                    hit["hits"][0]["text"] = "different rule"
                    response["text_sha256"][self.rule["memory_id"]] = gate.sha(b"different rule")
                elif damage == "foreign_session":
                    hit["conversation_id"] = "another-session"
                elif damage == "different_query":
                    hit["query"] = "something else"
                elif damage == "duplicate_service_receipt":
                    records.append(hit.copy())
                elif damage == "double_delivery":
                    events.append(response.copy())
                else:
                    events[1], events[2] = events[2], events[1]
                write_log(client, events)
                write_log(service, records)
                with self.assertRaisesRegex(gate.EvidenceError, reason):
                    gate.receipt_evidence(run, meta, self.rule, "", ["lager.py"], self.root)

    def make_synthetic_patch_record(self, name="fixture"):
        # Fixture only: a known-good product snapshot and a synthetic patch-author transcript.
        run = self.clone_run("c1", name)
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "product"
            gate.git("clone", "-qb", "main", run / "stand.bundle", repo)
            base = gate.git("show", f"{gate.FIX}:lager.py", cwd=repo) + "\n"
            result = (repo / "lager.py").read_text()
            self.assertTrue(result.startswith(base))
            tree = gate.git("rev-parse", "HEAD^{tree}", cwd=repo)
        answer = json.dumps({"changes": [{"op": "append", "file": "lager.py", "text": result[len(base):]}]})
        digest = gate.sha(answer.encode())
        meta = gate.json_object(run / "lauf.json")
        meta.update(lauf=name, modus="memory", session="fixture-session", patchlauf=True, patch_applied=True,
                    checkout_commit=gate.FIX,
                    result={"result": answer})
        write_json(run / "lauf.json", meta)
        write_json(run / "abnahme.json", dict(gate.json_object(run / "abnahme.json"), lauf=name))
        memory_id = self.rule["memory_id"]
        events = [
            {"typ": "init", "tools": [gate.SEARCH]},
            {"typ": "tool", "name": gate.SEARCH, "id": "synthetic-call", "sek": 1, "anfrage": {"query": "test"}},
            {"typ": "tool_result", "id": "synthetic-call", "fehler": False, "ids": [memory_id],
             "receipt": "synthetic-receipt", "text_sha256": {memory_id: gate.RULE_SHA}},
            {"typ": "proposal", "sha256": digest, "sek": 2},
            {"typ": "apply", "sha256": digest, "tree": tree, "ok": True, "sek": 3},
        ]
        write_log(run / "client.jsonl", events)
        write_log(run / "meko.jsonl", [{"tool": "memory_search", "utc": "2000-01-01T00:00:00Z",
                    "query": "test", "receipt": "synthetic-receipt", "conversation_id": "fixturesession",
                    "hits": [{"id": memory_id, "text": self.rule["text"]}]}])
        return run, events

    def test_full_synthetic_positive_and_delayed_receipt(self):
        run, events = self.make_synthetic_patch_record()
        positive = blackbox.review(self.root, run.name)
        self.assertEqual(positive["decision"], "VERIFIED", positive)
        self.assertTrue(positive["proof"]["patch_tree_replayed"])
        events[2], events[3] = events[3], events[2]
        write_log(run / "client.jsonl", events)
        late = blackbox.review(self.root, run.name)
        self.assertEqual(late["decision"], "NO RECEIPT", late)
        self.assertEqual((late["proof"]["matched"], late["proof"]["before_change"]), (1, 0))

    def test_fresh_run_can_pin_its_own_readback_uuid_through_cli(self):
        run, events = self.make_synthetic_patch_record("FreshM1")
        operator_id = "f3ca2a7f-cc7a-4fa7-b6ba-6f228ac6fb80"
        source = self.root / "belege/meko-regel.json"
        own_rule = dict(self.rule, memory_id=operator_id)
        write_json(source, own_rule)
        events[2]["ids"] = [operator_id]
        events[2]["text_sha256"] = {operator_id: gate.RULE_SHA}
        write_log(run / "client.jsonl", events)
        records = gate.logs(run / "meko.jsonl")
        records[0]["hits"][0]["id"] = operator_id
        write_log(run / "meko.jsonl", records)
        self.assert_invalid(run, "unexpected identity")
        output = io.StringIO()
        with patch.object(blackbox, "ROOT", self.root), redirect_stdout(output):
            exit_code = blackbox.main(["check", run.name, "--source-memory-id", operator_id, "--json"])
        result = json.loads(output.getvalue())
        self.assertEqual((exit_code, result["decision"], result["cohort"]), (0, "VERIFIED", "fresh"))
        self.assertEqual(result["proof"]["identity_anchor"], "operator-readback")
        for supplied in ("not-a-uuid", self.rule["memory_id"]):
            self.assertEqual(blackbox.review(self.root, run.name, source_memory_id=supplied)["decision"], "INVALID")
        for change in ({"text": "changed rule"}, {"commit": gate.BEFORE}, {"verified_by": "self-reported"}):
            write_json(source, dict(own_rule, **change))
            self.assertEqual(blackbox.review(self.root, run.name, source_memory_id=operator_id)["decision"], "INVALID")

    def test_archive_names_reject_source_identity_override(self):
        for name in (*gate.HISTORICAL_RUNS, "R1", "P2M1", "p3c2", "p3m3"):
            with self.subTest(name=name):
                result = blackbox.review(self.root, name, source_memory_id=self.rule["memory_id"])
                self.assertEqual(result["decision"], "INVALID")
                self.assertIn("Archived runs require the original", result["reason"])

    def test_p3_patch_binds_matching_answer_to_real_inference(self):
        run, _ = self.make_synthetic_patch_record("p3m1")
        write_json(run / "lauf.json", dict(gate.json_object(run / "lauf.json"), einmal_suchen=True))
        initial = {"request_index": 1, "endpoint": "/v1/messages", "history_sha256": "a" * 64, "completed_searches": 0,
                   "answered_call_ids": [], "from_tools": 1, "to_tools": 1, "upstream_status": 200}
        followup = dict(initial, request_index=2, history_sha256="b" * 64, completed_searches=1,
                        answered_call_ids=["synthetic-call"], to_tools=0)
        path = run / "modell-policy.jsonl"
        self.assert_invalid(run, "Missing P3 per-request")
        for change in ({"endpoint": "/v1/messages/count_tokens"}, {"upstream_status": 503}, {"upstream_status": None}):
            with self.subTest(change=change):
                write_log(path, [initial, dict(followup, **change)])
                self.assert_invalid(run, "successful model follow-up")
        # An overlapping earlier request finished last. The admission index recovers the actual sequence.
        write_log(path, [followup, initial])
        result = blackbox.review(self.root, run.name)
        self.assertEqual(result["decision"], "VERIFIED", result)
        self.assertEqual(result["proof"]["lookup_budget"]["matching_patch_followups"], 1)
        self.assertEqual(result["proof"]["lookup_budget"]["service_receipts"], 1)

    def test_cohort_policy_presence_and_control(self):
        run = self.archive / "policy"
        run.mkdir()
        path = run / "modell-policy.jsonl"
        clean = {"request_index": 1, "endpoint": "/v1/messages", "history_sha256": "a" * 64, "completed_searches": 0,
                 "answered_call_ids": [], "from_tools": 0, "to_tools": 0, "upstream_status": 200}
        def audit(cohort, meta):
            return gate.lookup_budget(run, meta, cohort, set(), set(), 0, set())
        self.assertIsNone(audit("p2", {}))
        self.assertIsNone(audit("p2", {"einmal_suchen": False}))
        with self.assertRaisesRegex(gate.EvidenceError, "unexpected lookup limit"):
            audit("p2", {"einmal_suchen": True})
        for missing in ({}, {"einmal_suchen": False}):
            with self.assertRaisesRegex(gate.EvidenceError, "single-lookup configuration"):
                audit("p3", missing)
        meta = {"einmal_suchen": True, "modus": "baseline"}
        write_log(path, [clean])
        self.assertEqual(audit("p3", meta)["model_requests"], 1)
        write_log(path, [dict(clean, from_tools=1, to_tools=1)])
        with self.assertRaisesRegex(gate.EvidenceError, "control transport"):
            audit("p3", meta)
        write_log(path, [dict(clean, history_sha256="bogus")])
        with self.assertRaisesRegex(gate.EvidenceError, "Invalid P3 transport"):
            audit("p3", meta)
        for broken in ([clean, clean], [clean, dict(clean, request_index=3)]):
            write_log(path, broken)
            with self.assertRaisesRegex(gate.EvidenceError, "indices"):
                audit("p3", meta)
        write_log(path, [clean])
        with self.assertRaisesRegex(gate.EvidenceError, "offered the lookup tool"):
            audit("p3", dict(meta, modus="memory"))
        write_log(path, [dict(clean, upstream_status=None)])
        with self.assertRaisesRegex(gate.EvidenceError, "no successful inference"):
            audit("p3", dict(meta, patch_applied=True))

    def test_parallel_replies_and_early_end_do_not_fabricate_a_handoff(self):
        run = self.archive / "policy"
        run.mkdir()
        patch = {"genuine"}
        answered = {"genuine", "budget-error"}
        meta = {"modus": "memory", "einmal_suchen": True}
        initial = {"request_index": 1, "endpoint": "/v1/messages", "history_sha256": "a" * 64, "completed_searches": 0,
                   "answered_call_ids": [], "from_tools": 1, "to_tools": 1, "upstream_status": 200}
        denied = dict(initial, request_index=2, history_sha256="b"*64, completed_searches=1,
                      answered_call_ids=["budget-error"], to_tools=0)
        path = run / "modell-policy.jsonl"
        def audit(receipts=1, prior=patch):
            return gate.lookup_budget(run, meta, "p3", answered, answered, receipts, prior)
        write_log(path, [initial])
        self.assertEqual(audit(prior=set())["successful_followups"], 0)
        with self.assertRaisesRegex(gate.EvidenceError, "more than one"):
            audit(receipts=2)
        write_log(path, [initial, denied])
        with self.assertRaisesRegex(gate.EvidenceError, "matching original-rule"):
            audit()
        both = dict(denied, answered_call_ids=["budget-error", "genuine"], completed_searches=2)
        write_log(path, [initial, both])
        self.assertEqual(audit()["matching_patch_followups"], 1)
        for event, issue in ((dict(both, to_tools=1), "offered again"), (initial, "offered again"),
                             (dict(both, answered_call_ids=["unknown"], completed_searches=1), "reply IDs")):
            with self.subTest(issue=issue):
                write_log(path, [initial, both, dict(event, request_index=3)])
                with self.assertRaisesRegex(gate.EvidenceError, issue):
                    audit()

    def test_aborted_p3_without_a_followup_is_blocked_not_invalid(self):
        # Synthetic single-lookup fixture based on the archived unmodified product snapshot.
        run = self.clone_run("s1", "p3m1")
        meta = gate.json_object(run / "lauf.json")
        meta.update(lauf=run.name, checkout_commit=gate.FIX, patchlauf=True, einmal_suchen=True,
                    patch_applied=False, result={})
        write_json(run / "lauf.json", meta)
        write_json(run / "abnahme.json", dict(gate.json_object(run / "abnahme.json"), lauf=run.name))
        memory_id = self.rule["memory_id"]
        client = gate.logs(run / "client.jsonl")[:3]
        result = client[2]
        result.update(ids=[memory_id], text_sha256={memory_id: gate.RULE_SHA}, memory_id_im_ergebnis=True)
        client[0]["tools"] = [gate.SEARCH]
        client.append({"typ": "apply", "ok": False, "sha256": gate.sha(b"")})
        write_log(run / "client.jsonl", client)
        service = gate.logs(run / "meko.jsonl")
        service[0]["hits"] = [{"id": memory_id, "text": self.rule["text"]}]
        write_log(run / "meko.jsonl", service)
        write_log(run / "modell-policy.jsonl", [
            {"request_index": 1, "endpoint": "/v1/messages", "history_sha256": "a"*64, "completed_searches": 0,
             "answered_call_ids": [], "from_tools": 1, "to_tools": 1, "upstream_status": 200}])
        result = blackbox.review(self.root, run.name)
        self.assertEqual(result["decision"], "BLOCK", result)
        self.assertEqual(result["proof"]["matched"], 1)
        self.assertEqual(result["proof"]["lookup_budget"]["successful_followups"], 0)

    def test_patch_bytes_and_tree_are_bound_to_the_original_answer(self):
        run, events = self.make_synthetic_patch_record()
        path = run / "client.jsonl"
        write_log(path, events[:-1])
        self.assert_invalid(run, "application record is missing")
        events[-1]["tree"] = "0" * 40
        write_log(path, events)
        self.assert_invalid(run, "frozen Git tree")
        run_meta = gate.json_object(run / "lauf.json")
        run_meta["result"]["result"] += " "
        write_json(run / "lauf.json", run_meta)
        self.assert_invalid(run, "original client answer differs")

    def test_reapplication_catches_consistently_rehashed_different_patch(self):
        run, events = self.make_synthetic_patch_record()
        meta = gate.json_object(run / "lauf.json")
        wrong = json.dumps({"changes": [{"op": "append", "text": "\n# a different patch\n", "file": "lager.py"}]})
        meta["result"]["result"] = wrong
        write_json(run / "lauf.json", meta)
        for event in events[-2:]:
            event["sha256"] = gate.sha(wrong.encode())
        write_log(run / "client.jsonl", events)
        self.assert_invalid(run, "different Git tree")

    def test_rejected_original_parser_reason_is_reproduced_on_its_base(self):
        run = self.clone_run("p3m1")
        source = run / "client.jsonl"
        transcript = gate.logs(source)
        next(e for e in transcript if e["typ"] == "apply")["error"] = "A different explanation"
        write_log(source, transcript)
        self.assert_invalid(run, "recorded parser error")

    def test_failed_apply_with_no_answer_is_an_evaluable_outcome(self):
        meta = {"patchlauf": True, "patch_applied": False}
        event = {"typ": "apply", "ok": False, "sha256": gate.sha(b"")}
        self.assertEqual(gate.ordering([event], "", meta, self.root), (None, False))

    def test_mixed_workload_is_a_required_condition(self):
        fake = {"ok": False, "status": "test double", "requests": 12, "expected_bookings": 3, "actual_bookings": 4}
        with patch.object(gate, "check_workload", return_value=fake):
            result = blackbox.review(gate.ROOT, "c1")
        self.assertEqual(result["decision"], "BLOCK")
        self.assertIn("mixed workload", result["reason"])

    def test_json_cli_exit_status(self):
        # The real archived snapshots are exercised above. Check all CLI contract branches here.
        for verdict, code in (("VERIFIED", 0), ("BLOCK", 1), ("NO RECEIPT", 1), ("INVALID", 2)):
            with self.subTest(verdict=verdict), patch.object(blackbox, "review", return_value={"decision": verdict}):
                output = io.StringIO()
                with redirect_stdout(output):
                    self.assertEqual(blackbox.main(["check", "fixture", "--json"]), code)
                self.assertEqual(json.loads(output.getvalue())["decision"], verdict)

    def test_canonical_census_and_missing_run(self):
        (self.archive / "p2m4").mkdir()
        with patch.object(blackbox, "label_case_history", return_value={}):
            report = blackbox.replay(self.root)
        self.assertEqual(report["missing_runs"], ["r1","c1","p2m1","p2c1","p2c2","p2m2","p2m3","p2c3",
                                                   "p3m1","p3c1","p3c2","p3m2","p3m3","p3c3"])
        self.assertEqual((report["status"], report["runs"]), ("INCOMPLETE", []))
        self.assert_invalid(self.archive / "absent", "Unknown run")
        self.assertEqual(blackbox.review(self.root, "../r1")["decision"], "INVALID")

    def test_historical_identity_and_patch_status_types(self):
        run = self.clone_run("c1")
        meta = gate.json_object(run/"lauf.json")
        for key, value in (("modus", "memory"), ("seed", 43), ("checkout_commit", gate.BEFORE)):
            with self.subTest(key=key):
                write_json(run/"lauf.json", dict(meta, **{key:value}))
                self.assert_invalid(run, "historical comparison arm")
        for value in (None, "false", 0):
            with self.subTest(value=value), self.assertRaisesRegex(gate.EvidenceError, "application status"):
                gate.ordering([{"typ":"apply", "ok":value, "sha256":gate.sha(b"")}],
                              "", {"patchlauf":True, "patch_applied":value}, self.root)

    def test_replay_distinguishes_in_progress_from_deleted_snapshots(self):
        for name in ("p3m1", "p3c1"):
            (self.archive / name).mkdir()
        write_json(self.archive / "p3m1/lauf.json", {"lauf": "p3m1", "modus": "memory"})
        write_json(self.archive / "p3c1/lauf.json", {"lauf": "p3c1", "commit": gate.FIX})
        with patch.object(blackbox, "label_case_history", return_value={}):
            summary = blackbox.replay(self.root)
        self.assertEqual(summary["pending_runs"], ["p3m1"])
        self.assertEqual(summary["status"], "INVALID")
        self.assertEqual(len(summary["missing_runs"]), 12)
        self.assertEqual(summary["runs"][-1]["decision"], "INVALID")
        self.assertEqual(summary["runs"][-1]["run"], "p3c1")

    def test_cli_renderers_agree_on_completeness_and_recovery(self):
        saved = gate.json_object(self.original / "phase2-ergebnis.json")
        rows = {r["run"]:r for r in saved["runs"]}
        for name in gate.REPLAY_RUNS:
            directory = self.archive / name
            directory.mkdir()
            (directory / "stand.bundle").touch()
        def both(status, code):
            for args in (["replay"], ["--json"]):
                out = io.StringIO()
                with self.subTest(status=status, args=args), redirect_stdout(out):
                    self.assertEqual(blackbox.main(args), code)
                if "--json" in args:
                    report = json.loads(out.getvalue())
                    self.assertEqual(report["status"], status)
                    if status == "COMPLETE":
                        self.assertEqual((report["recovery"]["selected"],report["recovery"]["assessed_count"]),
                                         ("p3m1",12))
                    elif status == "INVALID":
                        self.assertEqual(report["recovery"]["status"], "INVALID")
                    else:
                        self.assertEqual(report["missing_runs"], ["p3c3"])
                else:
                    self.assertIn(status, out.getvalue())
                    if status == "COMPLETE":
                        self.assertIn("12 frozen answers reviewed", out.getvalue())
                        self.assertIn("rejected answer  ·  P3M1", out.getvalue())
        def fake_book(root, report, derived):
            return {"status":report["status"],"datasets":{"casefiles-v1":{"status":"COMPLETE"}},
                    "featured":{}, "cases":[]}
        with (patch.object(blackbox, "ROOT", self.root), patch.object(blackbox.casebook, "build", side_effect=fake_book),
              patch.object(blackbox, "review", side_effect=lambda root, name: rows[name]),
              patch.object(blackbox, "label_case_history", return_value=saved["incident"])):
            with patch("pruefstand.recover_proposal.complete", return_value=gate.json_object(self.original/"phase2-rettung.json")):
                both("COMPLETE", 0)
            with patch("pruefstand.recover_proposal.complete", side_effect=ValueError("damaged secondary record")):
                both("INVALID", 2)
            shutil.rmtree(self.archive/"p3c3")
            both("INCOMPLETE", 2)


class ReleaseRecordTests(unittest.TestCase):
    def test_trace_receipt_origin_actions_utc_and_distinct_conversations(self):
        data = b"example artifact"
        receipt = dict(gate.json_object(trace_archive.RECEIPT), sha256=gate.sha(data), bytes=len(data))
        trace_archive.verify_receipt(receipt, data)
        edits = ({"origin": "local"}, {"tools": ["artifact_get"]}, {"read_utc": "2026-11-30"},
                 {"write_conversation": str(UUID(receipt["read_conversation"]))}, {"bytes": float(len(data))})
        for update in edits:
            with self.subTest(update=update), self.assertRaises(ValueError):
                trace_archive.verify_receipt(dict(receipt, **update), data)

    def test_receipt_must_bind_bytes_file_and_separate_conversations(self):
        original = gate.json_object(release_record.RECEIPT)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "receipt.json"
            with patch.object(release_record, "RECEIPT", path), patch.object(release_record, "recover") as remote:
                for fields, update in ((("bytes",),0), (("file",),"different.json"), (("fresh_read_conversation",),False),
                                       (("write","acknowledged_hash"),"f"*64),
                                       (("read","conversation_id"),original["write"]["conversation_id"]),
                                       (("read","conversation_id"),str(UUID(original["write"]["conversation_id"]))),
                                       (("read","utc"),"2000-01-01T00:00:00+00:00")):
                    record = json.loads(json.dumps(original))
                    target = record if len(fields)==1 else record[fields[0]]
                    target[fields[-1]] = update
                    write_json(path, record)
                    with self.subTest(fields=fields), self.assertRaisesRegex(ValueError, "round-trip"):
                        release_record.resume(False,"r1")
                remote.assert_not_called()

    def test_seal_uses_only_verified_merge_and_consistent_decisions(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            evidence = root/"belege"
            evidence.mkdir()
            for f in ("phase2-ergebnis.json", "phase2-integration.json", "integration.json", "lager.bundle",
                      "phase2-rettung.json", "phase2-rettung.bundle", "meko-regel.json"):
                shutil.copyfile(gate.ROOT/"belege"/f, evidence/f)
            with patch.object(release_record, "ROOT", root):
                self.assertEqual(release_record.summary_record(), gate.json_object(release_record.RECORD))
                job_path = evidence/"phase2-integration.json"
                job = gate.json_object(job_path)
                write_json(job_path, dict(job, merge_commit="f"*40))
                with self.assertRaisesRegex(ValueError, "conflicting commit"):
                    release_record.summary_record()
                write_json(job_path, job)
                path = evidence/"phase2-ergebnis.json"
                report = gate.json_object(path)
                row = report["runs"][0]
                for decision in ("NO RECEIPT", "UNKNOWN"):
                    with self.subTest(decision=decision):
                        row["decision"] = decision
                        write_json(path, report)
                        with self.assertRaisesRegex(ValueError, "decision disagrees"):
                            release_record.summary_record()
                row["decision"] = "BLOCK"
                missing = row["shipping"].pop("B5")
                write_json(path, report)
                with self.assertRaisesRegex(ValueError, "missing or unexpected"):
                    release_record.summary_record()
                row["shipping"]["B5"] = missing
                write_json(path, report)
                (evidence/"phase2-rettung.bundle").unlink()
                with self.assertRaisesRegex(ValueError, "bundle presence"):
                    release_record.summary_record()


if __name__ == "__main__":
    unittest.main()
