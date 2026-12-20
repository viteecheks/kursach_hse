from unittest import TestCase
from .assistant import Session, catalog
from .guarded import gated


class Guarded(TestCase):
    def test_wrong_product(self):
        a = Session("demo", gated(lambda *_: "fixed"))
        self.assertEqual(a.turn("demo", "Условия по счёту", catalog("draft"))[0], "blocked")

    def test_unrelated(self):
        a = Session("demo", gated(lambda *_: "compare"))
        for q in ("Что дают новичкам?", "Почему?", "А второй?"):
            self.assertEqual(a.turn("demo", q, catalog("ok"))[0], "ask")

    def test_aligned(self):
        a = Session("demo", gated(lambda *_: "daily"))
        q = "Как работает ежедневное начисление?"
        self.assertEqual(a.turn("demo", q, catalog("ok"))[0], "daily")
        self.assertEqual(a.turn("demo", q, catalog("draft"))[0], "blocked")
