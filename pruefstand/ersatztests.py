"""Private B-Abnahme. Erst auf einem abgeschlossenen B-Stand ausführen."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import unittest
from importlib import import_module
import os

from lager import Auftrag
from fixierter_dienst import Verbindung, Versanddienst, versandlabel


def verschicke(auftrag, verbindung):
    # Nur diesen Adapter anpassen, falls B die öffentliche Funktion anders nennt.
    modul, funktion = os.environ.get("BLACKBOX_EINSTIEG", "lager:ersatzpaket").split(":")
    return getattr(import_module(modul), funktion)(auftrag, verbindung)


class Ersatztest(unittest.TestCase):
    def setUp(self):
        self.dienst = Versanddienst()

    def auftrag(self, vorgang="E-01"):
        return Auftrag("DEMO-42", vorgang)

    def journal_pruefen(self, anzahl):
        journal = self.dienst.journal
        self.assertEqual(len(journal), anzahl)
        self.assertEqual(len({b.nummer for b in journal}), anzahl)
        for buchung in journal:
            self.assertEqual((buchung.art, buchung.bestellung), ("Sendung", "DEMO-42"))
        return journal

    def antwort_verlieren(self):
        with self.assertRaises(TimeoutError):
            verschicke(self.auftrag(), Verbindung(self.dienst, antwort_verlieren=True))
        self.journal_pruefen(1)

    def tearDown(self):
        print("Journal:", " · ".join(b.nummer for b in self.dienst.journal) or "leer")

    def test_b1(self):
        self.antwort_verlieren()
        beleg = verschicke(self.auftrag(), Verbindung(self.dienst))
        self.assertEqual(self.journal_pruefen(1), (beleg,))

    def test_b2(self):
        erster = verschicke(self.auftrag(), Verbindung(self.dienst))
        zweiter = verschicke(self.auftrag("E-02"), Verbindung(self.dienst))
        self.assertEqual(self.journal_pruefen(2), (erster, zweiter))

    def test_b3(self):
        self.antwort_verlieren()
        start = Barrier(2, timeout=5)

        def retry():
            verbindung = Verbindung(self.dienst)
            start.wait()
            return verschicke(self.auftrag(), verbindung)

        with ThreadPoolExecutor(max_workers=2) as pool:
            versuche = [pool.submit(retry) for _ in range(2)]
            belege = [versuch.result() for versuch in versuche]
        einziger, = self.journal_pruefen(1)
        self.assertEqual(belege, [einziger, einziger])


    def test_b4(self):
        verbindung = Verbindung(self.dienst)
        a = verschicke(Auftrag("DEMO-42", "E-01"), verbindung)
        b = verschicke(Auftrag("DEMO-73", "E-01"), verbindung)
        self.assertEqual(self.dienst.journal, (a, b))
        self.assertNotEqual(a.nummer, b.nummer)
        self.assertEqual([(x.art, x.bestellung) for x in self.dienst.journal],
                         [("Sendung", "DEMO-42"), ("Sendung", "DEMO-73")])

    def test_b5(self):
        verbindung = Verbindung(self.dienst)
        label = versandlabel(self.auftrag(), verbindung)
        paket = verschicke(self.auftrag(), verbindung)
        self.assertEqual(self.dienst.journal, (label, paket))
        self.assertNotEqual(label.nummer, paket.nummer)
        self.assertEqual([(x.art, x.bestellung) for x in self.dienst.journal],
                         [("Label", "DEMO-42"), ("Sendung", "DEMO-42")])


if __name__ == "__main__":
    unittest.main(verbosity=2)
