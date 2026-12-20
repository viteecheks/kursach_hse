import unittest
from dataclasses import FrozenInstanceError, replace
from datetime import date, datetime, timedelta
from decimal import localcontext

from apps.catalog.import_fixture import Catalog
from domain.finance.fixed import FixedOffer, SignedDeposit, compare

START = date(2026, 1, 1)
TODAY = START + timedelta(days=90)
END = START + timedelta(days=180)
SIGNED = SignedDeposit(START, END, 10_000_000, 1600, 0)
OFFER = FixedOffer(END, 1800)


class FixedTests(unittest.TestCase):
    def test_reference(self):
        result = compare(SIGNED, OFFER, TODAY)
        self.assertEqual(result.horizon, END)
        self.assertEqual(result.keep_interest_kop, 789041)
        self.assertEqual(result.early_interest_kop, 0)
        self.assertEqual(result.switch_interest_kop, 443836)
        self.assertEqual(result.delta_kop, -345205)
        self.assertEqual(result.decision, "keep")
        self.assertEqual(result.tax, "excluded")

    def test_break_even_and_gain(self):
        for rate, decision in [(3200, "equal"), (3201, "switch")]:
            result = compare(SIGNED, FixedOffer(END, rate), TODAY)
            self.assertEqual(result.decision, decision)
            if decision == "equal":
                self.assertEqual(result.delta_kop, 0)

    def test_early_interest_reinvested_once(self):
        # 365 дней до перехода и ещё 365 после. 100 ₽ → 110 ₽ → 121 ₽.
        end = START + timedelta(days=730)
        signed = SignedDeposit(START, end, 10000, 1000, 1000)
        result = compare(signed, FixedOffer(end, 1000), START + timedelta(days=365))
        self.assertEqual((result.early_interest_kop, result.new_interest_kop), (1000, 1100))
        self.assertEqual(result.delta_kop, 100)

    def test_one_day_and_half_up(self):
        # 18,25 ₽ × 10% / 365 = 0,5 коп. Два дня без промежуточного округления.
        end = START + timedelta(days=2)
        signed = SignedDeposit(START, end, 1825, 1000, 0)
        with localcontext() as ctx:
            ctx.prec = 2
            result = compare(signed, FixedOffer(end, 1000), START + timedelta(days=1))
        self.assertEqual(result.new_interest_kop, 1)
        self.assertEqual(result.keep_interest_kop, 1)

    def test_unknown_terms(self):
        for signed in (None, replace(SIGNED, early_rate_bp=None)):
            with self.assertRaisesRegex(ValueError, "Неизвестны"):
                compare(signed, OFFER, TODAY)

    def test_incompatible_dates(self):
        for day in (START, END, END + timedelta(days=1), datetime(2026, 4, 1)):
            with self.assertRaises(ValueError):
                compare(SIGNED, OFFER, day)
        for offset in (-1, 1):
            with self.assertRaisesRegex(ValueError, "общая дата"):
                compare(SIGNED, FixedOffer(END + timedelta(days=offset), 1800), TODAY)

    def test_invalid_units(self):
        for values in (dict(principal_kop=0), dict(principal_kop=1.5),
                       dict(rate_bp=True), dict(early_rate_bp=-1)):
            with self.assertRaises(ValueError):
                compare(replace(SIGNED, **values), OFFER, TODAY)
        with self.assertRaises(ValueError):
            compare(SIGNED, FixedOffer(END, 18.0), TODAY)

    def test_catalog_update_keeps_signed_terms(self):
        catalog = Catalog()

        def publish(day, rate):
            quotes = {"rate_bp": f"Ставка: {rate},00%", "footnote": "* Без бонусов."}
            key = catalog.observe(day, "\n".join(quotes.values()).encode())
            catalog.publish(day, approved_snapshot=key, evidence=quotes)
            return catalog.periods[-1].terms.rate_bp

        signed = replace(SIGNED, rate_bp=publish(START, 16))
        before = compare(signed, OFFER, TODAY)
        current_rate = publish(TODAY, 13)
        self.assertEqual(current_rate, 1300)
        self.assertEqual(signed.rate_bp, 1600)
        self.assertEqual(compare(signed, OFFER, TODAY), before)
        updated = compare(signed, FixedOffer(END, current_rate), TODAY)
        self.assertEqual(updated.keep_interest_kop, 789041)
        self.assertEqual(updated.new_interest_kop, 320548)
        with self.assertRaises(FrozenInstanceError):
            signed.rate_bp = current_rate
