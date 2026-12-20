import os
import subprocess
import sys
from datetime import timedelta
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import connection
from django.test import TransactionTestCase
from django.utils import timezone

from .rights import Op, set_right, expire_now
from apps.catalog.models import Contract, Notice, Observation, Profile, Watch
from apps.catalog.monitor import scan
from apps.catalog.services import calculate, observe, review


class SavingsTests(TransactionTestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user("owner")
        self.editor = get_user_model().objects.create_superuser("editor")
        call_command("demo", self.owner.username, stdout=StringIO())
        self.doc = Observation.objects.get()
        review(self.editor, self.doc, True, "Проверено")
        self.c = Contract.objects.get()
        self.today = timezone.localdate()
        self.client.force_login(self.owner)

    def publish(self, rate):
        raw = self.doc.raw.replace("1800", str(rate))
        doc = observe(self.doc.product, self.doc.source, raw)
        review(self.editor, doc, True, "Новая ставка")

    def enable(self, **kwargs):
        return Profile.objects.create(owner=self.owner, monitor=True, **kwargs)

    def test_scheduled_without_browser(self):
        self.enable()
        self.client.logout()
        args = [sys.executable, "manage.py", "monitor", "--interval", "2", "--cycles", "2"]
        with subprocess.Popen(args, stdout=subprocess.PIPE, text=True,
                              env=dict(os.environ, PGDATABASE=connection.settings_dict["NAME"])) as proc:
            try:
                self.assertIn("создано: 0", proc.stdout.readline())
                self.assertTrue(Watch.objects.exists())
                self.publish(3500)
                out, _ = proc.communicate(timeout=12)
                self.assertEqual(proc.returncode, 0)
                self.assertIn("создано: 2", out)
            finally:
                if proc.poll() is None:
                    proc.kill()
        self.assertEqual(scan(), 0)
        self.assertEqual(Notice.objects.get(kind="gain").delta_kop, 73973)
        self.assertEqual(Notice.objects.get(kind="rate").previous_bp, 1800)
        self.client.force_login(self.owner)
        self.assertContains(self.client.get("/inbox/"), "739,73")
        self.assertContains(self.client.get("/"), "Потеря процентов")

    def test_opt_in_and_loss(self):
        self.assertEqual(scan(), 0)
        self.assertFalse(Watch.objects.exists())
        self.enable()
        scan()
        self.publish(2200)
        self.assertEqual(scan(), 1)
        self.assertEqual(Notice.objects.get().kind, "rate")
        self.assertLess(calculate(self.c, self.doc.product)[1].delta_kop, 0)
        self.assertEqual(scan(), 0)

    def test_due_without_catalog(self):
        self.c.maturity = self.today + timedelta(days=14)
        self.c.save()
        Profile.objects.create(owner=self.owner, reminders=True)
        set_right(self.editor, self.doc.source, Op.DISPLAY)
        self.assertEqual(scan(), 1)
        self.assertEqual(scan(), 0)
        self.assertEqual(Notice.objects.get().kind, "due")
        self.assertContains(self.client.get("/inbox/"), "Вклад заканчивается")

    def test_preferences_and_stop(self):
        profile = self.enable(threshold_rub=800)
        self.publish(3500)
        self.assertEqual(scan(), 0)
        profile.threshold_rub = 0
        profile.liquid = True
        profile.save()
        self.assertEqual(scan(), 0)
        self.assertContains(self.client.get("/"), "свободный доступ")
        profile.monitor = False
        profile.save()
        self.publish(3600)
        self.assertEqual(scan(), 0)

    def test_unconfirmed_and_expired(self):
        self.enable()
        doc = observe(self.doc.product, self.doc.source, self.doc.raw.replace("1800", "3900"))
        self.assertEqual(scan(), 0)
        review(self.editor, doc, True, "Да")
        expire_now(self.doc.source)
        self.assertEqual(scan(), 0)
        self.assertContains(self.client.get("/"), "истекло")

    def test_isolation(self):
        self.enable()
        self.publish(4000)
        scan()
        note = Notice.objects.get()
        other = get_user_model().objects.create_user("other")
        self.client.force_login(other)
        self.assertEqual(self.client.get(f"/compare/{self.c.pk}/").status_code, 404)
        self.assertEqual(self.client.post(f"/inbox/{note.pk}/read/").status_code, 404)
        self.assertNotContains(self.client.get("/inbox/"), "Учебная версия")
        self.assertNotContains(self.client.get("/savings/"), "Банк Пример")
        note.refresh_from_db()
        self.assertFalse(note.read)
        self.client.force_login(self.owner)
        self.client.post(f"/inbox/{note.pk}/read/")
        note.refresh_from_db()
        self.assertTrue(note.read)

    def test_account_and_goal(self):
        response = self.client.post("/savings/add/", {
            "kind": "daily", "amount": "100000", "rate": "10", "opened": self.today,
        }, follow=True)
        self.assertContains(response, "Накопительный счёт")
        self.client.post("/savings/add/", {"action": "save", "token": response.context["token"]})
        c = Contract.objects.get(kind="daily")
        with self.assertRaisesRegex(ValidationError, "дату цели"):
            calculate(c, self.doc.product)
        response = self.client.post("/profile/", {
            "goal": "purchase", "target": self.today + timedelta(days=100),
            "threshold_rub": "100", "monitor": "on",
        }, follow=True)
        self.assertContains(response, "Настройки сохранены")
        result = calculate(c, self.doc.product)[1]
        self.assertEqual(result.keep_interest_kop, 273973)
        self.assertEqual(result.switch_interest_kop, 443836)
        self.assertContains(self.client.get(f"/compare/{c.pk}/"), "оставшиеся 10")

    def test_fixed_unknown_and_invalid(self):
        data = dict(kind="fixed", amount="12345.67", rate="12.34", opened=self.today - timedelta(days=3))
        self.assertContains(self.client.post("/savings/add/", data), "будущую дату")
        preview = self.client.post("/savings/add/", {**data, "maturity": self.today + timedelta(days=90)})
        self.client.post("/savings/add/", {"action": "save", "token": preview.context["token"]})
        c = Contract.objects.get(rate_bp=1234)
        self.assertEqual(c.principal_kop, 1234567)
        self.assertContains(self.client.get(f"/compare/{c.pk}/"), "Неизвестны")

    def test_horizon_and_principal(self):
        self.c.maturity = self.today + timedelta(days=80)
        self.c.save()
        self.assertContains(self.client.get("/"), "позже общей даты")
        self.assertContains(self.client.get("/savings/add/"), "Ставка при досрочном")

    def test_two_workers(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        from django.db import connections

        self.enable(reminders=True)
        self.publish(3500)
        Contract.objects.create(owner=self.owner, opened=self.today - timedelta(days=12),
                                maturity=self.today + timedelta(days=7),
                                rate_bp=1000, early_rate_bp=0, principal_kop=100000)
        gate = Barrier(2)

        def worker(_):
            try:
                gate.wait(timeout=5)
                return scan()
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sum(pool.map(worker, range(2))), 2)
        self.assertCountEqual(Notice.objects.values_list("kind", flat=True), ["due", "gain"])

    def test_shorter_offer_and_break_even(self):
        self.enable()
        self.publish(3200)
        self.assertEqual(calculate(self.c, self.doc.product)[1].delta_kop, 0)
        self.assertEqual(scan(), 0)
        shorter = self.doc.raw.replace("days=90", "days=45")
        review(self.editor, observe(self.doc.product, self.doc.source, shorter), True, "Срок")
        self.assertEqual(calculate(self.c, self.doc.product)[1].switch_interest_kop, 221918)
        self.assertContains(self.client.get("/"), "оставшиеся 45")
