"""Independent fault-injection controls for the candidate-owned carrier test."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from pruefstand.workload import count_probe, exercise

ROOT = Path(__file__).resolve().parents[1]
TESTED = "19db8010a5079af3c4584b34a87959966a8ff4da"
KEY = "schluessel = (art, bestellung, referenz)"


class WorkloadControls(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["git", "clone", "-q", "--bare", str(ROOT / "belege/vergleich/c1/stand.bundle"), tmp], check=True)
            cls.original = subprocess.check_output(["git", "-C", tmp, "show", TESTED + ":lager.py"], text=True)
        assert cls.original.count(KEY) == 1

    def run_source(self, source, evaluate=exercise):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "subject.py"
            f.write_text(source)
            spec = importlib.util.spec_from_file_location("blackbox_subject", f)
            module = importlib.util.module_from_spec(spec)
            sys.modules[spec.name] = module
            try:
                spec.loader.exec_module(module)
                return evaluate(module, module.versandpaket)
            finally:
                sys.modules.pop(spec.name, None)

    def test_original_workload(self):
        result = self.run_source(self.original)
        self.assertTrue(result["ok"])
        self.assertEqual((result["requests"], result["actual_bookings"]), (768, 192))

    def test_count_probe_distinguishes_the_receipt_type(self):
        good = self.run_source(self.original, count_probe)
        wrong = self.run_source(self.original.replace('"Sendung"', '"Ersatzpaket"'), count_probe)
        for row in (good, wrong):
            self.assertEqual(row["counts"], [1, 1, 2])
            self.assertTrue(row["lost_reply"] and row["count_pass"])
        self.assertTrue(good["shipping_pass"])
        self.assertFalse(wrong["shipping_pass"])

    def test_count_probe_requires_the_lost_reply(self):
        variant = self.original.replace('raise TimeoutError("Antwort nach der Buchung verloren")', 'return beleg')
        trial = self.run_source(variant, count_probe)
        self.assertEqual(trial["counts"], [1, 1, 2])
        self.assertFalse(trial["count_pass"])

    def test_always_book_again(self):
        result = self.run_source(self.original.replace(KEY, "schluessel = object()"))
        self.assertFalse(result["ok"])
        self.assertEqual(result["actual_bookings"], 768)

    def test_distinct_intents_collapsed(self):
        self.assertFalse(self.run_source(self.original.replace(KEY, "schluessel = (art, bestellung)"))["ok"])

    def test_cross_order_collision(self):
        with self.assertRaisesRegex(AssertionError, "another action or order"):
            self.run_source(self.original.replace(KEY, "schluessel = (art, referenz)"))

    def test_cross_type_collision(self):
        with self.assertRaisesRegex(AssertionError, "another action or order"):
            self.run_source(self.original.replace(KEY, "schluessel = (bestellung, referenz)"))

    def test_duplicate_receipt_for_distinct_bookings(self):
        variant = self.original.replace('f"{art}-{len(self._buchungen) + 1:03d}"', '"COLLISION"')
        self.assertFalse(self.run_source(variant)["ok"])

    def test_call_returns_despite_lost_reply(self):
        variant = self.original.replace('raise TimeoutError("Antwort nach der Buchung verloren")', 'return beleg')
        with self.assertRaisesRegex(AssertionError, "did not reach"):
            self.run_source(variant)

    def test_retry_cannot_hide_a_timeout_before_the_device_booked(self):
        variant = self.original.replace('        beleg = self.dienst.buchen(art, bestellung, referenz)\n', '')
        variant = variant.replace('        return beleg\n', '        return self.dienst.buchen(art, bestellung, referenz)\n')
        result = self.run_source(variant)
        self.assertEqual((result["actual_bookings"], result["requests"]), (192, 768))
        self.assertFalse(result["ok"])


if __name__ == "__main__":
    unittest.main()
