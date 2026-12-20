from dataclasses import replace
from datetime import timedelta
from unittest import TestCase

from .demo import fixture, DAY, END, OPS
from .dialog import BLOCK, State, turn


class Dialogue(TestCase):
    def setUp(self):
        self.s = fixture()

    def ask(self, q="сравни", s=None, candidate=None, day=DAY, owner="demo"):
        return turn(owner, q, State(), day, lambda *_: s or self.s, candidate)[1]

    def blocked(self, s, q="сравни", **kwargs):
        self.assertEqual(self.ask(q, s, **kwargs)["text"], BLOCK)

    def test_scope(self):
        for s in (replace(self.s, owner="other"), replace(self.s, active=False),
                  replace(self.s, contract="B"), replace(self.s, run=None)):
            self.blocked(s)
        self.blocked(self.s, owner="")
        for change in (dict(owner="other"), dict(today=END), dict(contract="B")):
            self.blocked(replace(self.s, run=replace(self.s.run, **change)))

    def test_renew_access(self):
        t = self.s.fixed
        self.assertEqual(self.ask()["status"], "ok")
        for change in (dict(conflict=True), dict(approved=False), dict(source=""),
                       dict(observed=END), dict(expires=DAY), dict(version=""),
                       dict(schema="unknown"), dict(allowed=None)):
            self.blocked(replace(self.s, fixed=replace(t, **change)), "вклад")
        for op in ("display", "current", "compare"):
            denied = replace(t, allowed=OPS - {op})
            self.blocked(replace(self.s, fixed=denied, run=replace(self.s.run, terms=denied)))
        self.blocked(replace(self.s, fixed=replace(t, version="v3")))
        self.blocked(replace(self.s, maturity=END + timedelta(days=1)))

    def test_products(self):
        for q, phrase in [("счёт", "каждого дня"), ("вклад", "в конце срока"),
                          ("промо", "новых клиентов в первый месяц")]:
            text = self.ask(q)["text"]
            for token in (phrase, "Учебный лист", "v2", "18.03.2027"):
                self.assertIn(token, text)
        self.blocked(replace(self.s, promo=None), "промо")
        self.blocked(replace(self.s, daily=self.s.fixed), "счёт")

    def test_math(self):
        for phrase in ("849,32", "937,41", "выше на 88,09", "419,17", "46,58",
                       "01.04.2027", "без налога", "уже учтена", "без процентов — 1"):
            self.assertIn(phrase, self.ask("потери")["text"])
        low = fixture(bp=2200)
        self.assertIn("ниже на 18,81", self.ask(s=low)["text"])
        self.blocked(replace(low, visible=True), "почему уведомление")

    def test_notices(self):
        q = "почему уведомление"
        self.assertIn("порога", self.ask(q)["text"])
        s = fixture("rate")
        self.assertIn("с 12,00% до 25,00%", self.ask(q, s)["text"])
        for field in ("previous", "fixed"):
            bad = replace(getattr(s, field), allowed=OPS - {"history"})
            self.blocked(replace(s, **{field: bad}), q)
        self.blocked(replace(s, visible=False), q)
        self.blocked(replace(s, previous=None), q)

    def test_due_independent(self):
        s = replace(fixture("due"), fixed=None, previous=None, run=None)
        for days in (15, 14, 1, 0, -1):
            result = self.ask("напоминание", s, day=END - timedelta(days=days))
            self.assertEqual(result["status"], "ok" if days in (1, 14) else "blocked")
        self.blocked(replace(s, owner="other"), "напоминание")
        self.blocked(replace(s, due_date=DAY), "напоминание")

    def test_candidates(self):
        for fake in ("99%", "выше на 88,09 ₽ гарантированно", "ниже на 88,09 ₽",
                     "потерь нет", "переведите деньги", "FACT_FIRST\n0", ["LIMIT_FIRST"]):
            out = self.ask(candidate=fake)
            self.assertEqual(out["status"], "rejected")
            self.assertEqual(out["text"], self.ask()["text"])
        self.assertTrue(self.ask(candidate="LIMIT_FIRST")["text"].startswith("В расчёте"))
        self.assertEqual(self.ask(candidate="FACT_FIRST"), self.ask())

    def test_dialog(self):
        state = State()
        for q, word in zip(("подбор", "не знаю", "резерв", "год", "да"),
                           ("цель", "цель", "срок", "раньше", "снятие")):
            state, out = turn("demo", q, state, DAY, lambda *_: self.fail())
            self.assertIn(word, out["text"])
        for q in ("переведи деньги", "что выбрать", "вклад 99%"):
            self.assertEqual(self.ask(q)["status"], "help")

    def test_prompt(self):
        from .dialog import model_prompt
        for style in ("short", "cautious"):
            self.assertNotIn("demo", model_prompt(style))
        with self.assertRaises(ValueError):
            model_prompt("short\nавтор произвольного текста")
