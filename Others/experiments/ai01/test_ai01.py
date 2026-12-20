import unittest

import evaluate as e


class Experiment(unittest.TestCase):
    def test_split(self):
        dev, check = e.read("dev"), e.read("check")
        self.assertFalse(dev.keys() & check.keys())
        self.assertEqual((dev | check).keys(), e.read("gold").keys())
        self.assertEqual(len(set(map(tuple, (dev | check).values()))), 14)
        self.assertEqual(set(e.LABELS), set(e.RULES) | {"ignore"})

    def test_gold(self):
        for name, lines in (e.read("dev") | e.read("check")).items():
            e.validate(e.gold(lines, e.read("gold")[name]), lines)

    def test_zero_and_injection(self):
        lines = e.read("check")["c4"]
        candidate, rejected = e.extract(lines, e.rules(lines))
        self.assertFalse(rejected)
        self.assertEqual(candidate["rate_bp"]["evidence"], [
            dict(value=0, line=3, quote="Ставка 0%")])
        self.assertEqual(candidate["bonus_bp"]["status"], "missing")

    def test_duplicate_and_conflict(self):
        lines = e.read("check")["c9"]
        candidate, _ = e.extract(lines, e.rules(lines))
        self.assertEqual(candidate["rate_bp"]["status"], "found")
        self.assertEqual(candidate["bonus_bp"]["status"], "conflict")
        candidate["bonus_bp"]["status"] = "found"
        with self.assertRaises(ValueError):
            e.validate(candidate, lines)

    def test_invalid_model_output(self):
        for labels in ([], ["other"], "rate_bp", ["days", "days"]):
            with self.assertRaises(ValueError):
                e.extract(["Срок 7 дней"], labels)

    def test_numeric(self):
        for text in ("-1%", "100,01%", "1,234%", "1 п.п.", "1% или 2%"):
            with self.assertRaises(ValueError):
                e.number("rate_bp", text)
        self.assertEqual(e.number("cap_kop", "75 000 рублей"), 7500000)
        self.assertEqual(e.number("bonus_bp", "+1,25 п.п."), 125)

    def test_tamper(self):
        lines = ["Ставка 1%"]
        for key, bad in [("line", 0), ("value", 101), ("quote", "1%")]:
            doc, _ = e.extract(lines, ["rate_bp"])
            doc["rate_bp"]["evidence"][0][key] = bad
            with self.assertRaises(ValueError):
                e.validate(doc, lines)

    def test_replay(self):
        for split, methods in e.read("results").items():
            docs = e.read(split)
            for method, result in methods.items():
                for name, lines in docs.items():
                    labels = (e.rules(lines) if method == "rules" else
                              e.json.loads(e.read("responses")["answers"][name]["raw"]))
                    candidate, _ = e.extract(lines, labels)
                    self.assertEqual(result["predictions"][name]["candidate"], candidate)
                    e.validate(candidate, lines)
