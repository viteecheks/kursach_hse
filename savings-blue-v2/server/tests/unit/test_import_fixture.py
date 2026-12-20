import unittest
from datetime import date

from apps.catalog.import_fixture import Catalog, FIXTURES, QUOTES, extract, replay

A, B = ((FIXTURES / f"{name}.txt").read_bytes() for name in "AB")
FIRST, SECOND = date(2026, 1, 1), date(2026, 1, 2)


class ImportTests(unittest.TestCase):
    def setUp(self):
        self.catalog = Catalog()
        self.key = self.catalog.observe(FIRST, A)
        self.catalog.publish(FIRST, approved_snapshot=self.key, evidence=QUOTES["A"])
        self.original = self.catalog.periods.copy()

    def test_replay_and_return(self):
        replay(self.catalog)
        replay(self.catalog)
        self.assertEqual(len(self.catalog.observations), 4)
        self.assertEqual(len(self.catalog.snapshots), 2)
        periods = self.catalog.periods
        self.assertEqual([(p.start.day, p.terms.rate_bp) for p in periods],
                         [(1, 1000), (3, 1050), (4, 1000)])
        self.assertEqual(periods[0].snapshot, periods[2].snapshot)
        self.assertEqual(periods[1].terms.footnote, "Бонус действует 15 дней.")
        self.assertEqual(dict(periods[1].evidence), QUOTES["B"])

    def test_stale_approval(self):
        key = self.catalog.observe(SECOND, B)
        self.catalog.publish(SECOND, approved_snapshot=key, evidence=QUOTES["B"])
        with self.assertRaisesRegex(ValueError, "Устаревшее"):
            self.catalog.publish(FIRST, approved_snapshot=self.key, evidence=QUOTES["A"])
        self.assertEqual(len(self.catalog.periods), 2)
        self.assertEqual(self.catalog.periods[-1].snapshot, key)

    def test_independent_changes(self):
        for field, old, new in [("footnote", b"30", b"15"), ("rate_bp", b"00%", b"50%")]:
            with self.subTest(field=field):
                catalog = Catalog()
                key = catalog.observe(FIRST, A)
                catalog.publish(FIRST, approved_snapshot=key, evidence=QUOTES["A"])
                key = catalog.observe(SECOND, A.replace(old, new))
                quotes = QUOTES["A"] | {field: QUOTES["B"][field]}
                self.assertEqual(catalog.publish(SECOND, approved_snapshot=key,
                                                 evidence=quotes), (field,))

    def test_layout_only(self):
        key = self.catalog.observe(SECOND, A.replace(b" ", b"  "))
        self.assertNotEqual(key, self.key)
        self.assertEqual(self.catalog.publish(SECOND, approved_snapshot=key,
                                              evidence=QUOTES["A"]), ())
        self.assertEqual(self.catalog.periods, self.original)

    def test_missing_or_wrong_quotes(self):
        key = self.catalog.observe(SECOND, B)
        cases = [None, {}, QUOTES["A"]]
        for field in QUOTES["B"]:
            cases.append({k: v for k, v in QUOTES["B"].items() if k != field})
            cases.extend(QUOTES["B"] | {field: value} for value in ("", "  ", "чужая цитата"))
        for quotes in cases:
            with self.subTest(quotes=quotes), self.assertRaisesRegex(ValueError, "цитаты"):
                self.catalog.publish(SECOND, approved_snapshot=key, evidence=quotes)
            self.assertEqual(self.catalog.periods, self.original)

    def test_no_approval_or_wrong_snapshot(self):
        self.catalog.observe(SECOND, B)
        for approval in (None, "", " ", self.key):
            with self.assertRaisesRegex(ValueError, "одобрения"):
                self.catalog.publish(SECOND, approved_snapshot=approval, evidence=QUOTES["B"])
            self.assertEqual(self.catalog.periods, self.original)

    def test_missing_footnote(self):
        for suffix in (b"", b"*   "):
            catalog = Catalog()
            key = catalog.observe(FIRST, A.split(b"*")[0] + suffix)
            with self.assertRaises(ValueError):
                catalog.publish(FIRST, approved_snapshot=key, evidence=QUOTES["A"])
            self.assertFalse(catalog.periods)

    def test_wrong_units_and_ambiguous_rate(self):
        for raw in (A.replace(b"%", b""), A.splitlines(keepends=True)[0] + A):
            with self.assertRaises(ValueError):
                extract(raw)

    def test_conflicting_observation(self):
        with self.assertRaises(ValueError):
            self.catalog.observe(FIRST, B)
        self.assertEqual(self.catalog.observations, {FIRST: self.key})
