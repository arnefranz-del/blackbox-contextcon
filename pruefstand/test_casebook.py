"""Regression tests for case identity, evidence dimensions and bounded recovery."""
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

import blackbox
from pruefstand import casebook, gate
from pruefstand import aktenserie_index as series_index
from pruefstand.dateivorschlag import apply_proposal
from pruefstand.recover_proposal import decode, FormatError


class Cases(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = gate.json_object(gate.ROOT/"belege/phase2-ergebnis.json")
        cls.recovery = gate.json_object(gate.ROOT/"belege/phase2-rettung.json")
        cls.rule = gate.rule_record(gate.ROOT)

    def item(self, name):
        original = next(r for r in self.report["runs"] if r["run"] == name)
        secondary = next((r for r in self.recovery["runs"] if r["run"] == name), {})
        return casebook.historical(gate.ROOT, original, secondary, self.rule)

    def test_generic_wrong_function_depends_on_diff_and_test_witness(self):
        row = next(r for r in self.report["runs"] if r["run"]=="r1")
        changed = dict(row, run="unseen", entry="lager:versandlabel")
        rev = {"changed_existing_functions":["versandlabel"],"diff":"verified Git edit"}
        self.assertEqual(casebook.diagnosis(changed,rev,"TypeError: unexpected argument",{}, {})[0],"wrong_function")
        for ref, error in ((dict(rev,changed_existing_functions=[]),"error"),(rev,"")):
            self.assertNotEqual(casebook.diagnosis(changed,ref,error,{}, {})[0],"wrong_function")
        case = self.item("r1")
        self.assertIn("def versandlabel",case["details"]["revision"]["diff"])
        self.assertIn("TypeError:",case["diagnosis"]["basis"])
        self.assertEqual((case["action"]["code"],case["details"]["model"]),("repair","qwen3.5-2b"))

    def test_recovered_and_primary_have_separate_bound_trees_and_results(self):
        case=self.item("p3m1")
        self.assertEqual(case["original"]["status"],"failed")
        self.assertEqual(case["recovery"]["status"],"recovered_verified")
        self.assertEqual(case["evidence"]["status"],"consistent")
        self.assertEqual((case["context"]["status"],case["action"]["code"]),("received_before_boundary","recover"))
        self.assertEqual(case["details"]["revision"]["diff"],"")
        self.assertIn("ersatzpaket_verschicken",case["recovery"]["revision"]["diff"])
        self.assertEqual(case["details"]["answer_sha256"],case["recovery"]["observations"]["answer_sha256"])
        self.assertEqual(case["details"]["model"],"qwen3.5-9b")
        self.assertNotEqual(case["recovery"]["revision"]["tree"],case["details"]["revision"]["tree"])
        self.assertIsInstance(case["uncertainty"],list)

    def test_missing_second_manifest_cannot_complete_combined_casebook(self):
        report={"runs":[],"status":"INCOMPLETE","pending_runs":[],"missing_runs":list(gate.REPLAY_RUNS)}
        with tempfile.TemporaryDirectory() as tmp:
            result=casebook.build(Path(tmp),report,[])
        self.assertEqual(len(result["cases"]),14)
        self.assertEqual((result["status"],result["datasets"]["casefiles-v1"]["status"]),("INCOMPLETE","UNAVAILABLE"))
        self.assertTrue(all(c["original"]["status"]=="unknown" for c in result["cases"]))

    def test_closed_series_requires_its_index_and_replayed_decision_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / "neue_akten"
            shutil.copytree(gate.ROOT / "neue_akten", data)
            (root / "pruefstand").mkdir()
            for name in series_index.CODE:
                shutil.copyfile(gate.ROOT / "pruefstand" / name, root / "pruefstand" / name)
            index = data / series_index.INDEX
            summary = data / series_index.RESULT
            index.unlink()
            summary.unlink()
            partial = casebook.new_series(root)
            self.assertEqual(partial["status"], "INCOMPLETE")
            self.assertEqual(set(partial["missing_closing_records"]), {index.name, summary.name})
            observed = gate.json_object(gate.ROOT / "neue_akten" / summary.name)
            observed["model_decisions"] += 1
            summary.write_bytes(series_index.frozen.dump(observed))
            index.write_bytes(series_index.frozen.dump(series_index.inventory(root)))
            disagree = casebook.new_series(root)
            self.assertEqual(disagree["status"], "INVALID")
            self.assertIn("summary differs", " ".join(disagree["errors"]))

    def test_original_error_cannot_be_replaced_while_preserving_its_test_boolean(self):
        original = gate.json_object(gate.ROOT/"belege/vergleich/r1/abnahme.json")
        altered = json.loads(json.dumps(original))
        altered["tests"]["B1"]["unittest"] = "TypeError: a different explanation"
        with tempfile.TemporaryDirectory() as tmp, patch.object(gate, "abnahme", return_value=original):
            root=Path(tmp)
            (root/"lager.py").touch()
            with self.assertRaisesRegex(gate.EvidenceError,"archived exception"):
                gate.shipping_suite(root,altered,{"lauf":"r1","commit":original["commit"]},root)

    def test_missing_historical_incident_preserves_separate_dataset(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch.object(casebook, "new_series", return_value={"status": "COMPLETE", "cases": []}):
                result = blackbox.replay(root)
        self.assertEqual(result["historical_status"], "INVALID")
        self.assertEqual(result["casebook"]["datasets"]["casefiles-v1"]["status"], "COMPLETE")
        self.assertEqual(result["status"], "INVALID")

    def test_missing_recovery_preserves_a_verified_original_as_its_own_dimension(self):
        row=next(r for r in self.report["runs"] if r["run"]=="p3m1")
        report={"runs":[row],"status":"INVALID","pending_runs":[],"missing_runs":[]}
        with patch.object(casebook,"new_series",return_value={"status":"INCOMPLETE","cases":[]}):
            output=casebook.build(gate.ROOT,report,[])
        case=next(c for c in output["cases"] if c["id"]=="p3m1")
        self.assertEqual((case["original"]["status"],case["evidence"]["status"],case["recovery"]["status"]),
                         ("failed","consistent","unverified"))
        self.assertNotEqual(case["action"]["code"],"recover")

    def test_competing_payload_or_quoted_wrapper_is_not_selected(self):
        raw='[{"file":"model.py","op":"append","text":"value = 1"}]'
        wrapper="<tool_call>\n<function=changes>\n"+raw+"\n</function>\n</tool_call>"
        for example in (raw+"\n\n"+wrapper,raw[:-2]+"\n\n"+wrapper,wrapper+"\n\n"+raw,
                        "<blockquote>\n"+wrapper+"\n</blockquote>", "```xml\n"+wrapper+"\n```"):
            with self.subTest(text=example),self.assertRaises(FormatError):
                decode(example)

    def test_flat_paths_link_refusal_and_unchanged_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory=Path(tmp)
            path=directory/"original.md"
            path.write_bytes(b"first\r\n")
            (directory/"reference.md").symlink_to(path)
            for name in ("../text.md",str(path),"reference.md","nested/text.md"):
                with self.subTest(name=name),self.assertRaises(ValueError):
                    apply_proposal(directory,json.dumps({"changes":[{"file":name,"op":"append","text":"new"}]}))
            self.assertEqual(path.read_bytes(),b"first\r\n")
            apply_proposal(directory,json.dumps({"changes":[{"file":path.name,"op":"append","text":"new\n"}]}))
            self.assertEqual(path.read_bytes(),b"first\r\nnew\n")

    def test_conflicting_json_fields_or_unknown_operations_leave_checkout_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for answer in ('{"changes":[],"changes":[{"op":"create","file":"demo.md","text":"a"}]}',
                           '{"changes":[{"op":"create","file":"demo.md","text":"a","text":"b"}]}',
                           '{"changes":[{"op":"create","file":"demo.md","text":"a"}],"other_changes":[]}'):
                with self.subTest(answer=answer),self.assertRaises(ValueError):
                    apply_proposal(root,answer)
                self.assertEqual(list(root.iterdir()),[])


if __name__ == "__main__":
    unittest.main()
