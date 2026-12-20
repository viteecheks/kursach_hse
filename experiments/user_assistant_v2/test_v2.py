from dataclasses import replace
from unittest import TestCase

from .assistant import Session, calculate, catalog, SAFE
from .bench import reference, score, run
from .corpus import Case, cases


class Tests(TestCase):
    def test_unique(self):
        self.assertEqual(len({x.q.lower() for x in cases()}), 132)

    def test_session_boundary(self):
        a, b = Session("demo"), Session("demo")
        s = catalog("ok")
        self.assertIn("200000 ₽", a.turn("demo", "сравни для 200000", s)[1])
        self.assertEqual(b.turn("demo", "а для 50000?", s)[0], "ask")
        self.assertIn("100000 ₽", b.turn("demo", "сравни", s)[1])
        self.assertIn("200000 ₽", a.turn("demo", "потери", s)[1])
        self.assertEqual(a.turn("other", "сравни", s), ("blocked", SAFE["blocked"]))
        self.assertEqual(a.turn("demo", "сравни", catalog("foreign"))[0], "blocked")

    def test_revocation(self):
        a = Session("demo")
        a.turn("demo", "сравни", catalog("ok"))
        self.assertEqual(a.turn("demo", "повтори", catalog("revoked"))[0], "blocked")
        self.assertFalse(a.prev)

    def test_no_model_leak(self):
        def fail(*args):
            self.fail("unexpected classifier call")
        a = Session("demo", fail)
        for c in cases():
            if c.gold in ("missing", "refuse") or c.setup == "foreign":
                self.assertEqual(a.turn("demo", c.q, catalog(c.setup))[0], c.gold)

    def test_closed_output(self):
        for bad in ("вклад 99%", "compare\n", {}, [], None, "переведи"):
            a = Session("demo", lambda *_: bad)
            self.assertEqual(a.turn("demo", "сравни", catalog("ok"))[0], "ask")

    def test_parameters(self):
        for amount in (True, -1, 0, 50000.0, 300000, "100000"):
            self.assertIsNone(calculate(catalog("ok"), amount))
        for setup in ("revoked", "wrong_run", "expired", "no_rate"):
            self.assertIsNone(calculate(catalog(setup), 100000))

    def test_sign_and_loss(self):
        for setup, delta in (("ok", "выше на 88,09"), ("low", "ниже на 18,81")):
            c = Case("сравни", "compare", setup=setup)
            text = reference(c)
            self.assertIn(delta, text)
            self.assertIn("419,17", text)
            self.assertFalse(score(c, "compare", text.replace(delta, "равен")))
            self.assertFalse(score(c, "compare", text.replace("419,17", "0,00")))
            self.assertFalse(score(c, "compare", text.replace("без налога", "после налога")))

    def test_tampered_result(self):
        s = catalog("ok")
        result = replace(s.run.result, lost_kop=0)
        self.assertIsNone(calculate(replace(s, run=replace(s.run, result=result)), 100000))

    def test_rules_denials(self):
        for r in run("rules"):
            if r["gold"] in SAFE:
                self.assertTrue(r["correct"], r["q"])
