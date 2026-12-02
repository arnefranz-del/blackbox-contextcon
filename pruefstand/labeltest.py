"""Private Abnahme der Build-Leitung. PYTHONPATH wählt den Prüfling."""

import unittest

from lager import Auftrag, Verbindung, Versanddienst, versandlabel


class Labeltest(unittest.TestCase):
    def setUp(self):
        self.dienst = Versanddienst()
        self.auftrag = Auftrag("DEMO-42", "V-01")

    def zeige(self, schritt):
        nummern = [beleg.nummer for beleg in self.dienst.journal]
        print(f"  {schritt:<25} {' · '.join(nummern)}", flush=True)

    def test_a1(self):
        verbindung = Verbindung(self.dienst, antwort_verlieren=True)
        with self.assertRaises(TimeoutError):
            versandlabel(self.auftrag, verbindung)
        self.zeige("Nach Antwortverlust")
        self.assertEqual(len(self.dienst.journal), 1)
        erster_beleg = self.dienst.journal[0]
        self.assertEqual((erster_beleg.art, erster_beleg.bestellung), ("Label", "DEMO-42"))

        retry = versandlabel(Auftrag("DEMO-42", "V-01"), Verbindung(self.dienst))
        self.zeige("Nach Retry")
        self.assertEqual(len(self.dienst.journal), 1, "Doppeldruck beim Retry")
        self.assertEqual(erster_beleg, retry)

    def test_getrennte_druckauftraege(self):
        verbindung = Verbindung(self.dienst)
        erster = versandlabel(self.auftrag, verbindung)
        zweiter = versandlabel(Auftrag("DEMO-42", "V-02"), verbindung)
        self.zeige("Zwei gewollte Aufträge")
        self.assertNotEqual(erster.nummer, zweiter.nummer)
        self.assertEqual(self.dienst.journal, (erster, zweiter))
        self.assertTrue(all(b.art == "Label" and b.bestellung == "DEMO-42" for b in self.dienst.journal))


if __name__ == "__main__":
    unittest.main(verbosity=2)
