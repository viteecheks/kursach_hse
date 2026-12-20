import unittest
from datetime import date

from domain.finance.daily import daily_interest_kop


class DailyTests(unittest.TestCase):
    def test_changes_before_snapshot(self):
        # По 10 ₽ в день, с 11 по 20 апреля включительно по 20 ₽.
        total = daily_interest_kop(date(2026, 4, 1), date(2026, 4, 30), 3_650_000, 1000, {
            date(2026, 4, 11): 3_650_000, date(2026, 4, 21): -3_650_000,
        })
        self.assertEqual(total, 40_000)

    def test_round_only_at_payout(self):
        self.assertEqual(daily_interest_kop(date(2026, 4, 1), date(2026, 4, 2), 1825, 1000, {}), 1)

    def test_bad_movements(self):
        day = date(2026, 4, 1)
        for changes in ({day: -101}, {date(2026, 5, 1): 1}, {day: 0.5}):
            with self.assertRaises(ValueError):
                daily_interest_kop(day, day, 100, 1000, changes)
