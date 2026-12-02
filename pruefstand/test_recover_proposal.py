"""Offline controls for secondary recovery; primary evidence is read-only."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from pruefstand import recover_proposal as recovery


def wrapper(payload):
    return "<tool_call>\n<function=changes>\n" + payload + "\n</function>\n</tool_call>"


class RecoveryTests(unittest.TestCase):
    def test_literal_string_survives_decoding_and_original_apply(self):
        text = '\n# A quote " and unicode ä, spacing  \n'
        raw = json.dumps([{"file": "module.py", "op": "append", "text": text}], ensure_ascii=True)
        answer = 'Example in prose: print("wrong")\n\n' + wrapper(raw)
        decoded, ops = recovery.decode(answer)
        self.assertEqual(decoded, raw)
        self.assertEqual(recovery.operation_proof(decoded, ops)["operations"][0]["text_sha256"], recovery.digest(text))
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            path = directory / "module.py"
            path.write_bytes(b"existing\n")
            recovery.apply_proposal(directory, '{"changes":' + decoded + '}')
            self.assertEqual(path.read_text(), "existing\n" + text)

    def test_prose_and_ambiguous_or_incomplete_wrappers_never_become_operations(self):
        raw = '[{"file":"module.py","op":"create","text":"pass"}]'
        self.assertIsNone(recovery.decode("Use this:\n```python\nprint('x')\n```"))
        cases = [wrapper(raw) * 2, wrapper(raw)[:-1], wrapper(raw).replace("<function=changes>", "<function=something>"),
                 "```xml\n"+wrapper(raw)+"\n```", "~~~text\n"+wrapper(raw)+"\n~~~", "Example: "+wrapper(raw),
                 "    "+wrapper(raw), wrapper(raw)+" is the documentation example.",
                 wrapper(raw.replace('"text":"pass"', '"text":"bad","text":"pass"')),
                 wrapper('[{"op":"append","file":"x","text":"y","ignored":"z"}]'), wrapper("[]"),
                 wrapper("{bad}"), wrapper(raw) + '\n{"changes":' + raw + '}',
                 wrapper(raw) + "\n<function", wrapper(raw.replace("pass", "\\ud800")),
                 wrapper('[{"op":"replace","file":"x","text":"y"}]')]
        for example in cases:
            with self.subTest(example=example):
                with self.assertRaises(recovery.FormatError):
                    recovery.decode(example)

    def test_original_validator_still_refuses_invalid_edit(self):
        raw = '[{"file":"does-not-exist.py","op":"replace","old":"x","text":"new"}]'
        payload, _ = recovery.decode(wrapper(raw))
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError, "Operation does not match"):
                recovery.apply_proposal(Path(tmp), '{"changes":' + payload + '}')
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_publication_keeps_existing_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "proof"
            recovery.install_once(archive, b"first")
            recovery.install_once(archive, b"first")
            with self.assertRaisesRegex(recovery.gate.EvidenceError, "Original evidence preserved"):
                recovery.install_once(archive, b"other")
            self.assertEqual(archive.read_bytes(), b"first")

    def test_full_record_requires_all_runs_and_checks_existing_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            evidence = root / "belege"
            evidence.mkdir()
            with self.assertRaisesRegex(recovery.gate.EvidenceError, "Completed primary evidence"):
                recovery.complete(root)
            self.assertFalse((evidence / recovery.REPORT).exists())
            for name in recovery.RUNS:
                run = evidence / "vergleich" / name
                run.mkdir(parents=True)
                (run / "abnahme.json").write_text("{}")
            def screened(_root, name, _space, _merge):
                return {"run": name, "status":"no_enclosed_operations"}
            with patch.object(recovery, "inspect_run", side_effect=screened):
                report = recovery.complete(root)
                self.assertEqual((report["assessed_count"], report["selected"], report["bundle"]), (12, None, None))
                self.assertEqual(recovery.complete(root, verify_only=True), report)
                self.assertIsNone(recovery.verified_selection(root))
                record = evidence / recovery.REPORT
                original = record.read_bytes()
                report["runs"][-1]["status"] = "rejected_format"
                record.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
                with self.assertRaisesRegex(recovery.gate.EvidenceError, "differs from the archived report"):
                    recovery.verified_selection(root)
                record.write_bytes(original)
                record.write_bytes(record.read_bytes() + b" ")
                with self.assertRaisesRegex(recovery.gate.EvidenceError, "differs from the archived report"):
                    recovery.complete(root)

    def test_control_with_enclosed_operations_is_visible_without_execution(self):
        name = "p3c1"
        op = '[{"op":"append","file":"lager.py","text":"model-authored"}]'
        answer = wrapper(op)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run = root / "belege/vergleich" / name
            run.mkdir(parents=True)
            (run/"lauf.json").write_text(json.dumps({"lauf": name, "commit": "test-original", "modus": "baseline",
                             "patch_applied": False, "result": {"result": answer}}))
            (run/"client.jsonl").write_text(json.dumps({"typ": "proposal", "sha256": recovery.digest(answer)})+"\n")
            # The historical product gate is exercised on real snapshots in separate tests.
            fake = {"run": name, "commit": "test-original", "decision": "BLOCK",
                    "shipping": {k: {"ok":False} for k in recovery.gate.SHIPPING_CASES},
                    "proof": {"receipts":[]}}
            work = root / "new"
            with patch.object(recovery.gate, "check", return_value=fake):
                row = recovery.inspect_run(root, name, work, True)
            self.assertEqual(row["status"], "no_preproposal_source")
            self.assertEqual(row["array_sha256"], recovery.digest(op))
            self.assertFalse(work.exists())

    def test_real_p3m1_candidate_and_separate_merge(self):
        row = recovery.preview(recovery.gate.ROOT, "p3m1")
        self.assertEqual((row["original_shipping_passed"], row["status"]), (0, "recovered_verified"))
        proof = row["handoff"]
        self.assertLess(proof["tool_event"], proof["result_event"])
        self.assertLess(proof["result_event"], proof["proposal_event"])
        self.assertLess(proof["proposal_event"], proof["primary_apply_event"])
        self.assertEqual(proof["text_sha256"], recovery.gate.RULE_SHA)
        for result in (row["candidate"], row["merge"]):
            self.assertTrue(result["ok"])
            self.assertEqual([len(c["journal"]) for c in result["shipping"].values()], [1,2,1,2,2])
            self.assertEqual((result["workload"]["requests"], result["workload"]["actual_bookings"]), (768,192))
        self.assertNotEqual(row["candidate"]["commit"], row["merge"]["commit"])


if __name__ == "__main__":
    unittest.main()
