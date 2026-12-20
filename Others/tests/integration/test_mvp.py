from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.catalog.models import Contract, Notice, PairCheck, Product, Profile, Source, Watch
from apps.catalog.monitor import scan
from apps.catalog.permissions import Op, grant_demo
from apps.catalog.services import evaluate
from tests.mvp import publish, verify_target
from .rights import set_right


class MVPTests(TestCase):
    def setUp(self):
        users = get_user_model()
        self.owner = users.objects.create_user("first")
        self.other = users.objects.create_user("second")
        self.editor = users.objects.create_superuser("editor")
        self.client.force_login(self.owner)
        self.day = timezone.localdate()
        self.end = self.day + timedelta(days=90)
        self.data = dict(kind="fixed", amount="100 000,00", rate="16", early="0",
                         opened=self.day - timedelta(days=90), maturity=self.end)
        self.url = reverse("add")

    def create(self, **changes):
        preview = self.client.post(self.url, {**self.data, **changes})
        response = self.client.post(self.url, dict(action="save", token=preview.context["token"]))
        self.assertRedirects(response, "/profile/")
        return Contract.objects.filter(owner=self.owner).latest("pk")

    def catalog(self):
        self.source = Source.objects.create(name="Учебный источник")
        grant_demo(self.source, timezone.now() + timedelta(days=10))
        self.g = Product.objects.create(bank="Г", name="Тест")
        self.e = Product.objects.create(bank="Е", name="Контроль")
        publish(self.editor, self.source, self.g, 1700, self.day)
        publish(self.editor, self.source, self.e, 1200, self.day)
        self.profile = Profile.objects.create(owner=self.owner, monitor=True, reminders=True,
                                              threshold_rub=1600, target=self.end)

    def test_preview_only_cancel_and_explicit_save(self):
        self.assertContains(self.client.get("/inbox/"), self.url)
        r = self.client.post(self.url, self.data)
        self.assertContains(r, "Досрочная ставка — 0%")
        token = r.context["token"]
        edit = self.client.post(self.url, dict(action="edit", token=token))
        self.assertEqual(edit.context["form"]["early"].value(), "0")
        self.client.post(self.url, dict(action="save", token=token))
        r = self.client.post(self.url, {**self.data, "early": ""})
        self.assertContains(r, "неизвестна")
        token = r.context["token"]
        self.client.post(self.url, dict(action="cancel", token=token))
        self.client.post(self.url, dict(action="save", token=token))
        self.assertFalse(Contract.objects.exists())
        r = self.client.post(self.url, self.data)
        token = r.context["token"]
        for _ in range(2):
            self.client.post(self.url, dict(action="save", token=token, amount=10))
        self.assertEqual(Contract.objects.get().principal_kop, 10000000)
        self.assertFalse(Profile.objects.exists())

    def test_owner_switch_and_bad_input(self):
        for invalid in [dict(rate="-1"), dict(maturity=""), dict(amount="0"), dict(early="17")]:
            r = self.client.post(self.url, {**self.data, **invalid})
            self.assertContains(r, "autofocus")
            self.assertNotIn("token", r.context)
        token = self.client.post(self.url, self.data).context["token"]
        self.client.force_login(self.other)
        self.client.post(self.url, dict(action="save", token=token))
        self.assertFalse(Contract.objects.exists())

    def test_full_route_two_contracts_three_events(self):
        self.catalog()
        fixed = self.create()
        daily = self.create(kind="daily", rate="11", early="99", maturity="x")
        self.assertIsNone(daily.early_rate_bp)
        self.assertContains(self.client.get("/inbox/"), "Ещё не проверяли")
        self.assertEqual(scan(), 0)
        self.assertEqual(PairCheck.objects.count(), 4)
        self.assertEqual(PairCheck.objects.filter(succeeded_at=None).count(), 0)
        self.assertContains(self.client.get("/inbox/"), "ниже порога")
        decision = publish(self.editor, self.source, self.g, 1800, self.day)
        self.assertContains(self.client.get("/inbox/"), "Ожидается новая проверка")
        self.assertEqual(scan(), 3)
        self.assertEqual(scan(), 0)
        self.assertEqual(Notice.objects.get(kind="gain").contract, daily)
        self.assertEqual(Notice.objects.filter(kind="rate").count(), 2)
        for notice in Notice.objects.all():
            page = self.client.get(reverse("event_result", args=[notice.pk]))
            self.assertLessEqual(decision.decided_at, notice.created_at)
            self.assertLessEqual(notice.created_at, page.context["calculated_at"])
            self.assertEqual(page.context["r"].delta_kop,
                             -345205 if notice.contract == fixed else 172603)
            self.assertEqual(page.context["product"], self.g)
            self.assertContains(page, f"#event-{notice.pk}")
        self.client.force_login(self.other)
        self.assertNotContains(self.client.get("/inbox/"), "Последний успех")
        self.assertFalse(Notice.objects.filter(contract__owner=self.other).exists())

    def test_failure_rolls_back_pair_then_retries(self):
        self.catalog()
        fixed = self.create()
        scan()
        old = PairCheck.objects.get(product=self.g)
        reference = Watch.objects.get(product=self.g).version
        publish(self.editor, self.source, self.g, 1800, self.day)

        def fail_one(c, v, p, t):
            if v.rate_bp == 1800:
                raise TimeoutError("не выводить")
            return evaluate(c, v, p, t)

        with patch("apps.catalog.monitor.evaluate", side_effect=fail_one):
            self.assertEqual(scan(), 0)
        failed = PairCheck.objects.get(product=self.g)
        self.assertEqual(failed.succeeded_at, old.succeeded_at)
        self.assertGreater(failed.attempted_at, failed.succeeded_at)
        self.assertEqual(Watch.objects.get(product=self.g).version, reference)
        page = self.client.get("/inbox/")
        self.assertContains(page, "Проверено частично")
        self.assertNotContains(page, "не выводить")
        self.assertEqual(scan(), 1)
        self.assertEqual(scan(), 0)
        fixed.refresh_from_db()
        self.assertIsNotNone(fixed.term_checked_at)

    def test_pause_revoke_and_missing_anchor(self):
        self.catalog()
        self.create()
        scan()
        before = PairCheck.objects.get(product=self.g).succeeded_at
        Profile.objects.update(monitor=False)
        scan()
        self.assertContains(self.client.get("/inbox/"), "На паузе")
        self.assertEqual(PairCheck.objects.get(product=self.g).succeeded_at, before)
        Profile.objects.update(monitor=True)
        publish(self.editor, self.source, self.g, 1800, self.day)
        scan()
        pk = Notice.objects.get().pk
        set_right(self.editor, self.source, Op.DISPLAY)
        page = self.client.get(f"/inbox/?return_to={pk}")
        self.assertContains(page, "больше недоступно")
        self.assertNotContains(page, "Г · Тест")
        self.assertNotContains(page, "ниже порога")
        scan()
        self.assertEqual(PairCheck.objects.get(product=self.g).outcome, PairCheck.Outcome.SOURCE)

    @override_settings(MONITOR_INTERVAL_SECONDS=15)
    def test_quiet_is_not_stopped(self):
        self.catalog()
        self.create()
        scan()
        with patch("django.utils.timezone.now", return_value=timezone.now()+timedelta(seconds=31)):
            self.assertContains(self.client.get("/inbox/"), "Нет свежей проверки")

    def test_nonzero_early_interest_and_target(self):
        self.catalog()
        c = self.create(early="5")
        publish(self.editor, self.source, self.g, 1800, self.day)
        page = self.client.get(reverse("pair_result", args=[c.pk, self.g.pk]))
        result = page.context["r"]
        self.assertEqual((result.early_interest_kop, result.new_interest_kop,
                          result.switch_interest_kop, result.delta_kop), (123288, 449308, 572596, -216445))
        self.assertContains(page, "Итого доход при переходе")

    def test_sandbox_guard(self):
        target = "test_mvp_" + "a"*24
        verify_target(target, target, 1, 1)
        for name, actual, oid in ((target, "kursach_demo", 1), ("kursach_demo", "kursach_demo", 1),
                                  (target, target, 2)):
            with self.assertRaises(RuntimeError):
                verify_target(name, actual, 1, oid)

    def test_prefill_and_changes_wait_for_an_actual_run(self):
        self.catalog()
        for kind in ("fixed", "daily"):
            form = self.client.get(self.url, {"example": kind}).context["form"]
            self.assertEqual(form.initial["kind"], kind)
            self.assertEqual(form.initial["opened"], self.day - timedelta(days=90))
        self.assertFalse(Contract.objects.exists())
        self.create()
        scan()
        success = PairCheck.objects.get(product=self.g).succeeded_at
        self.client.post("/profile/", {"goal": "growth", "target": self.end,
                                      "monitor": "on", "threshold_rub": "1599"})
        self.profile.refresh_from_db()
        self.assertGreater(self.profile.settings_changed_at, success)
        self.assertContains(self.client.get("/inbox/"), "Ожидается новая проверка")
        self.assertEqual(PairCheck.objects.get(product=self.g).succeeded_at, success)
        scan()
        self.assertNotContains(self.client.get("/inbox/"), "Ожидается новая проверка")

    def test_catalog_and_exact_threshold(self):
        self.create(kind="daily", rate="11")
        profile = Profile.objects.create(owner=self.owner, target=self.end, monitor=True)
        self.assertContains(self.client.get("/inbox/"), "Каталог пуст")
        source = Source.objects.create(name="Учебный")
        grant_demo(source, timezone.now() + timedelta(days=1))
        product = Product.objects.create(bank="Г", name="Тест")
        publish(self.editor, source, product, 1800, self.day)
        Contract.objects.update(principal_kop=3650000)
        profile.threshold_rub = 631
        profile.save()
        self.assertEqual(scan(), 0)
        profile.threshold_rub = 630
        profile.save()
        self.assertEqual(scan(), 1)
        self.assertEqual(Notice.objects.get().delta_kop, 63000)
        self.assertEqual(scan(), 0)

    def test_threshold_739_and_740_and_foreign_profile(self):
        self.catalog()
        self.create()
        second = Profile.objects.create(owner=self.other, monitor=False, reminders=False)
        before = Profile.objects.filter(pk=second.pk).values().get()
        self.profile.threshold_rub = 740
        self.profile.save()
        scan()
        publish(self.editor, self.source, self.g, 3500, self.day)
        self.assertEqual(scan(), 1)
        self.assertEqual(Notice.objects.get().kind, "rate")
        self.profile.threshold_rub = 739
        self.profile.save()
        self.assertEqual(scan(), 1)
        self.assertEqual(Notice.objects.get(kind="gain").delta_kop, 73973)
        self.assertEqual(scan(), 0)
        self.assertEqual(Profile.objects.filter(pk=second.pk).values().get(), before)
        self.assertFalse(PairCheck.objects.filter(contract__owner=self.other).exists())

    def test_feed_batches_checks_without_falling_back(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        self.catalog()
        self.create()
        scan()
        with CaptureQueriesContext(connection) as small:
            self.assertContains(self.client.get("/inbox/"), "Г · Тест")
        for index in range(18):
            product = Product.objects.create(bank="Е", name=str(index))
            publish(self.editor, self.source, product, 1100, self.day)
        with CaptureQueriesContext(connection) as large:
            self.assertContains(self.client.get("/inbox/"), "Е · 17")
        self.assertEqual(len(small), len(large))
        replacement = Source.objects.create(name="Замена")
        grant_demo(replacement, timezone.now() + timedelta(days=1))
        publish(self.editor, replacement, self.g, 1800, self.day)
        set_right(self.editor, replacement, Op.HISTORY)
        page = self.client.get("/inbox/")
        self.assertNotContains(page, "Г · Тест")
        self.assertContains(page, "Е · Контроль")
