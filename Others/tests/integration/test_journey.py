from datetime import datetime, timedelta
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection
from django.test import Client, TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from apps.catalog.models import Contract, Notice, Observation, Product, Profile, Source
from apps.catalog.monitor import scan
from apps.catalog.permissions import Op, grant_demo
from apps.catalog.services import observe, review
from apps.catalog.templatetags.units import duration
from .rights import set_right


def sample():
    editor = get_user_model().objects.create_superuser("reviewer")
    owner = get_user_model().objects.create_user("sample")
    call_command("demo", owner.username, stdout=StringIO())
    fixed = Contract.objects.get(owner=owner)
    daily = Contract.objects.create(owner=owner, kind="daily", opened=fixed.opened,
                                    principal_kop=fixed.principal_kop, rate_bp=1100)
    Profile.objects.create(owner=owner, monitor=True, reminders=True, target=fixed.maturity)
    doc = Observation.objects.get()
    review(editor, observe(doc.product, doc.source, doc.raw.replace("1800", "1000")), True, "Старт")
    scan()
    review(editor, observe(doc.product, doc.source, doc.raw), True, "Вторая редакция")
    scan()
    return editor, owner, fixed, daily, doc


class JourneyTests(TestCase):
    def setUp(self):
        self.now = timezone.make_aware(datetime(2026, 4, 1, 12))
        clock = patch("django.utils.timezone.now", return_value=self.now)
        clock.start()
        self.addCleanup(clock.stop)
        self.editor, self.owner, self.a, self.d, self.doc = sample()
        self.client.force_login(self.owner)
        self.notice = Notice.objects.get(contract=self.a)
        self.card = reverse("event_card", args=[self.notice.pk])
        self.result = reverse("event_result", args=[self.notice.pk])

    def publish(self, bp, days=90, source=None):
        raw = self.doc.raw.replace("1800", str(bp)).replace("days=90", f"days={days}")
        doc = observe(self.doc.product, source or self.doc.source, raw)
        if not hasattr(doc, "decision"):
            review(self.editor, doc, True, "Синтетика")
        return doc

    def test_two_products_two_contracts_and_recalculation(self):
        self.assertEqual(scan(), 0)
        self.assertEqual(self.notice.kind, "rate")
        self.assertEqual(Notice.objects.filter(contract=self.d).count(), 2)
        self.assertContains(self.client.get("/inbox/"), self.card)
        self.assertContains(self.client.get(self.card), self.result)
        with CaptureQueriesContext(connection) as before:
            page = self.client.get(self.result)
        self.assertEqual(page.context["r"].delta_kop, -345205)
        self.assertEqual(page.context["case"].lost_kop, 394521)
        self.assertContains(page, f"/inbox/?return_to={self.notice.pk}#event-{self.notice.pk}")
        self.assertIn("no-store", page["Cache-Control"])
        for i in range(19):
            p = Product.objects.create(name=f"Чужой вариант {i}", bank="Пример")
            raw = self.doc.raw.replace(str(self.doc.product), str(p))
            review(self.editor, observe(p, self.doc.source, raw), True, "Тест")
        with CaptureQueriesContext(connection) as after:
            page = self.client.get(self.result)
        self.assertEqual(len(after), len(before))
        self.assertNotContains(page, "Чужой вариант")
        daily = Notice.objects.get(contract=self.d, kind="gain")
        page = self.client.get(reverse("event_result", args=[daily.pk]))
        self.assertEqual(page.context["r"].delta_kop, 172603)
        self.assertEqual(page.context["contract"], self.d)
        self.assertContains(self.client.get("/offers/"), reverse(
            "pair_card", args=[self.a.pk, self.doc.product_id]))
        self.publish(3200)
        page = self.client.get(self.result)
        self.assertContains(page, "Условия обновились")
        self.assertContains(page, "Доход одинаковый")
        self.assertFalse(Notice.objects.filter(read=True).exists())

    def test_rights_and_identity_on_each_step(self):
        self.client.get(self.card)
        stranger = get_user_model().objects.create_user("another")
        Profile.objects.create(owner=stranger)
        self.client.force_login(stranger)
        for url in (self.card, self.result, reverse("pair_card", args=[self.a.pk, self.doc.product_id]),
                    reverse("pair_result", args=[self.a.pk, self.doc.product_id])):
            self.assertEqual(self.client.get(url).status_code, 404)
        self.client.force_login(self.owner)
        set_right(self.editor, self.doc.source, Op.COMPARE)
        self.assertNotContains(self.client.get(self.result), "3 452")
        self.assertIsNone(self.client.get(self.result).context.get("version"))
        set_right(self.editor, self.doc.source, Op.DISPLAY)
        for url in (self.card, self.result):
            self.assertEqual(self.client.get(url).status_code, 404)
        b = Source.objects.create(name="Разрешённый Б")
        grant_demo(b, self.now + timedelta(days=10))
        self.publish(2100, source=b)
        scan()
        self.publish(2300, source=b)
        scan()
        self.assertEqual(scan(), 0)
        n = Notice.objects.filter(contract=self.a, kind="rate").latest("pk")
        self.assertEqual(n.previous_bp, 2100)
        self.assertEqual(self.client.get(reverse("event_result", args=[n.pk])).context["version"].rate_bp, 2300)
        unavailable = self.client.get(self.result)
        self.assertContains(unavailable, "Уведомление недоступно", status_code=404)
        self.assertNotContains(unavailable, self.doc.product.name, status_code=404)
        self.assertIn("no-store", unavailable["Cache-Control"])

    def test_due_not_an_offer_and_ended(self):
        self.a.maturity = self.now.date() + timedelta(days=14)
        self.a.save()
        scan()
        due = Notice.objects.get(kind="due")
        self.assertEqual(self.client.get(reverse("event_card", args=[due.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("due_result", args=[
            self.notice.pk, self.doc.product_id])).status_code, 404)
        choices = reverse("due_choices", args=[due.pk])
        url = reverse("due_card", args=[due.pk, self.doc.product_id])
        self.assertContains(self.client.get(choices), url)
        self.assertContains(self.client.get(url), "позже общей даты")
        set_right(self.editor, self.doc.source, Op.DISPLAY)
        self.assertContains(self.client.get(choices), "Нет доступных")
        self.assertContains(self.client.get("/inbox/"), choices)
        with patch("django.utils.timezone.now", return_value=self.now + timedelta(days=14)):
            self.assertEqual(self.client.get(url).status_code, 302)
            self.client.force_login(self.owner)
            self.assertContains(self.client.get(url), "Договор завершён")
            self.assertNotContains(self.client.get(url), "Настройки всех вкладов")
            self.assertNotContains(self.client.get("/inbox/"), choices)

    def test_post_csrf_repeat_and_logout(self):
        c = Client(enforce_csrf_checks=True)
        c.force_login(self.owner)
        url = reverse("mark_read", args=[self.notice.pk])
        self.assertEqual(c.get(url).status_code, 405)
        self.assertEqual(c.post(url).status_code, 403)
        c.get("/inbox/")
        token = c.cookies["csrftoken"].value
        for _ in range(2):
            r = c.post(url, {"csrfmiddlewaretoken": token})
            self.assertEqual(r.url, f"/inbox/#event-{self.notice.pk}")
            self.assertEqual(c.get("/inbox/").context["unread"], 2)
        c.logout()
        self.assertEqual(c.get(self.result).status_code, 302)

    def test_reference_cases(self):
        for c, amount, old, new, horizon, days, expected in (
            (self.d, 100000, 12, 14, 90, 90, 49315),
            (self.d, 100000, 14, 12, 90, 90, -49315),
            (self.a, 100000, 16, 18, 90, 90, -345205),
            (self.a, 100000, 10, 34, 90, 90, 345205),
            (self.d, 120000, 12, 15, 60, 45, -14794),
            (self.d, 120000, 12, 17, 60, 45, 14795),
        ):
            c.rate_bp = old * 100
            c.principal_kop = amount * 100
            c.save()
            Profile.objects.update(target=self.now.date() + timedelta(days=horizon))
            self.publish(new * 100, days)
            page = self.client.get(reverse("pair_result", args=[c.pk, self.doc.product_id]))
            self.assertEqual(page.context["r"].delta_kop, expected)
            if days < horizon:
                self.assertContains(page, "15 дней без процентов")

    def test_validation_states_and_duration(self):
        self.assertEqual([duration(n) for n in (1, 2, 5, 11, 21, 90)],
                         ["1 день", "2 дня", "5 дней", "11 дней", "21 день", "90 дней"])
        self.a.early_rate_bp = None
        self.a.save()
        self.assertContains(self.client.get(self.card), "Неизвестны")
        Profile.objects.update(liquid=True)
        self.assertContains(self.client.get(self.result), "свободный доступ")
        with patch("django.utils.timezone.now", return_value=self.now + timedelta(hours=36)):
            self.assertContains(self.client.get(self.result), "Нет свежей")

    def test_settings_matrix_and_background(self):
        for monitor, reminders in ((False, False), (True, False), (False, True), (True, True)):
            with self.subTest(monitor=monitor, reminders=reminders):
                data = {"goal": "growth", "threshold_rub": 0}
                if monitor:
                    data["monitor"] = "on"
                if reminders:
                    data["reminders"] = "on"
                self.assertEqual(self.client.post("/profile/", data).status_code, 302)
                profile = Profile.objects.get(owner=self.owner)
                self.assertEqual((profile.monitor, profile.reminders), (monitor, reminders))
                c = Contract.objects.create(owner=self.owner, opened=self.a.opened,
                    maturity=self.now.date() + timedelta(days=7), principal_kop=10000000,
                    rate_bp=1600, early_rate_bp=0)
                scan()
                self.publish(2200 + c.pk)
                scan()
                self.assertEqual(scan(), 0)
                self.assertEqual(Notice.objects.filter(contract=c, kind="due").count(), int(reminders))
                self.assertEqual(Notice.objects.filter(contract=c, kind="rate").count(), int(monitor))

    def test_new_owner_empty_and_form_entry(self):
        user = get_user_model().objects.create_user("new")
        self.client.force_login(user)
        self.assertContains(self.client.get("/inbox/"), "Пока событий нет")
        self.assertContains(self.client.get("/offers/"), "Действующих договоров нет")
        for kind in ("fixed", "daily"):
            response = self.client.post("/savings/add/", {
                "kind": kind, "amount": "100000", "rate": "12", "opened": "2026-01-01",
                "maturity": "2026-06-30", "early": "",
            })
            self.assertEqual(response.status_code, 200)
            response = self.client.post("/savings/add/", {"action": "save", "token": response.context["token"]})
            self.assertEqual(response.status_code, 302)
            c = Contract.objects.get(owner=user, kind=kind)
            url = reverse("pair_result", args=[c.pk, self.doc.product_id])
            self.assertContains(self.client.get(url), "Неизвестны" if kind == "fixed" else "Укажите дату")

    def test_legacy_and_revoked_previous_version(self):
        b = Source.objects.create(name="Б")
        grant_demo(b, self.now + timedelta(days=30))
        self.publish(2300, source=b)
        scan()
        rate = Notice.objects.filter(kind="rate", contract=self.a).latest("pk")
        result = reverse("event_result", args=[rate.pk])
        self.assertEqual(self.client.get(result).status_code, 200)
        set_right(self.editor, self.doc.source, Op.HISTORY)
        self.assertEqual(self.client.get(result).status_code, 404)
        self.assertEqual(self.client.post(reverse("mark_read", args=[rate.pk])).status_code, 404)
        set_right(self.editor, self.doc.source, Op.HISTORY, True, prior=True)
        rate.previous_version = None
        rate.save(update_fields=["previous_version"])
        self.assertEqual(self.client.get(result).status_code, 404)
