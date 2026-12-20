import sqlite3
import subprocess
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from uuid import UUID

from apps.jobs.maturity import Holding, run_once

DEPOSIT = Holding(7, date(2027, 4, 15), "Europe/Moscow")
DUE = datetime(2027, 3, 31, 21, tzinfo=timezone.utc)  # Полночь 1 апреля в Москве.


class MaturityTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "demo.sqlite3"

    def events(self):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute("SELECT * FROM maturity_events").fetchall()

    def test_local_midnight_and_retries(self):
        self.assertFalse(run_once(self.path, DEPOSIT, DUE - timedelta(seconds=1)))
        self.assertTrue(run_once(self.path, DEPOSIT, DUE))
        original = self.events()
        key, event_id, kind, holding_id, maturity, created = original[0]
        self.assertEqual(key, "holding-7-maturity-2027-04-15-d14")
        self.assertEqual(UUID(event_id).version, 4)
        self.assertEqual(kind, "maturity.due.v1")
        self.assertEqual((holding_id, maturity, created), (7, "2027-04-15", DUE.isoformat()))
        for days in (0, 1, 13):
            self.assertFalse(run_once(self.path, DEPOSIT, DUE + timedelta(days=days)))
        self.assertEqual(self.events(), original)

    def test_late_entry(self):
        self.assertTrue(run_once(self.path, DEPOSIT, DUE + timedelta(days=13)))
        self.assertFalse(run_once(self.path, DEPOSIT, DUE + timedelta(days=13, hours=1)))

    def test_closed_or_expired(self):
        self.assertFalse(run_once(self.path, replace(DEPOSIT, active=False), DUE))
        for days in (14, 15):
            self.assertFalse(run_once(self.path, DEPOSIT, DUE + timedelta(days=days)))
        self.assertFalse(self.path.exists())

    def test_missing_zone(self):
        with self.assertRaises(ValueError):
            run_once(self.path, DEPOSIT, DUE.replace(tzinfo=None))

    def test_different_holding_or_new_maturity(self):
        self.assertTrue(run_once(self.path, DEPOSIT, DUE))
        self.assertTrue(run_once(self.path, replace(DEPOSIT, holding_id=8), DUE))
        renewed = replace(DEPOSIT, maturity=date(2027, 5, 15))
        self.assertTrue(run_once(self.path, renewed, DUE + timedelta(days=30)))
        self.assertEqual(len(self.events()), 3)

    def test_concurrent_connections(self):
        barrier = Barrier(4)

        def attempt(_):
            barrier.wait(timeout=5)
            return run_once(self.path, DEPOSIT, DUE)

        with ThreadPoolExecutor(max_workers=4) as pool:
            self.assertEqual(sum(pool.map(attempt, range(4))), 1)
        self.assertEqual(len(self.events()), 1)

    def test_retry_after_failed_write(self):
        run_once(self.path, replace(DEPOSIT, holding_id=8), DUE)
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("""CREATE TRIGGER fail AFTER INSERT ON maturity_events
                          BEGIN SELECT RAISE(ABORT, 'test failure'); END""")
            with self.assertRaisesRegex(sqlite3.IntegrityError, "test failure"):
                run_once(self.path, DEPOSIT, DUE)
            self.assertEqual(len(self.events()), 1)
            db.execute("DROP TRIGGER fail")
        self.assertTrue(run_once(self.path, DEPOSIT, DUE))
        self.assertFalse(run_once(self.path, DEPOSIT, DUE))
        self.assertEqual(len(self.events()), 2)

    def test_process_restart(self):
        cmd = [sys.executable, "-m", "apps.jobs.maturity", str(self.path)]
        for expected in (1, 0):
            output = subprocess.check_output(cmd, text=True, timeout=15)
            self.assertEqual(output.strip(), f"Создано событий: {expected}")
        self.assertEqual(len(self.events()), 1)
