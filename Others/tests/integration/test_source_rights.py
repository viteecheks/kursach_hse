from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.exceptions import ValidationError
from django.test import TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from apps.catalog.permissions import Op, grant_demo
from .rights import set_right
from apps.catalog.models import Contract, Notice, Observation, Profile, Source, Watch
from apps.catalog.monitor import scan
from apps.catalog.services import observe, review


class SourceRightsTests(TransactionTestCase):
    def setUp(self):
        self.editor = get_user_model().objects.create_superuser("editor")
        self.owners = [get_user_model().objects.create_user(f"owner{i}") for i in (1, 2)]
        for owner in self.owners:
            call_command("demo", owner.username, stdout=StringIO())
            Profile.objects.create(owner=owner, monitor=True, reminders=True)
        self.base = Observation.objects.get()
        self.a = self.base.source
        self.b = Source.objects.create(name="Б")
        grant_demo(self.b, timezone.now() + timedelta(days=30))
        review(self.editor, self.base, True, "Учебное основание А")
        scan()
        self.a2 = self.publish(self.a, 3517)
        self.assertEqual(scan(), 4)
        for owner in self.owners:
            self.notices(owner).filter(kind="rate").update(read=True)

    def notices(self, owner):
        return Notice.objects.filter(contract__owner=owner)

    def publish(self, source, rate):
        raw = self.base.raw.replace("1800", str(rate))
        doc = observe(self.base.product, source, raw)
        review(self.editor, doc, True, f"Учебная проверка {rate}")
        return doc

    def revoke(self):
        set_right(self.editor, self.a, Op.DISPLAY)

    def test_revoked_a_to_b_to_b2(self):
        self.revoke()
        b = self.publish(self.b, 2100)
        created = scan()
        self.assertEqual(Watch.objects.filter(version=b.decision.version).count(), 2)
        self.assertFalse(Notice.objects.filter(previous_bp=3517).exists())
        self.assertEqual(created, 0)
        b2 = self.publish(self.b, 2300)
        self.assertEqual(scan(), 2)
        self.assertEqual(scan(), 0)
        for user in self.owners:
            event = self.notices(user).get(version=b2.decision.version)
            self.assertEqual(event.previous_bp, 2100)
            self.client.force_login(user)
            page = self.client.get("/inbox/")
            self.assertNotContains(page, "35,17%")
            self.assertContains(page, "21%")
            self.assertContains(page, "23%")

    def test_old_feed_and_counter(self):
        self.revoke()
        for user in self.owners:
            self.client.force_login(user)
            page = self.client.get("/inbox/")
            self.assertEqual(page.context["unread"], 0)
            self.assertFalse(page.context["notices"])
            self.assertNotContains(page, "35,17%")
            self.assertNotContains(page, "Банк Пример")
            self.assertNotContains(page, "/compare/")
            self.assertEqual(self.client.get("/savings/").context["unread"], 0)

    def test_old_read_endpoint(self):
        self.revoke()
        for user in self.owners:
            self.client.force_login(user)
            for event in self.notices(user):
                response = self.client.post(reverse("mark_read", args=[event.pk]))
                self.assertEqual(response.status_code, 404)
            self.assertEqual(self.notices(user).filter(read=False).count(), 1)

    def test_expiry_instant_and_independent_due(self):
        now = timezone.now()
        now += timedelta(seconds=5)
        set_right(self.editor, self.a, Op.DISPLAY, True, prior=True, until=now)
        Contract.objects.update(maturity=timezone.localdate(now) + timedelta(days=14))
        with patch("django.utils.timezone.now", return_value=now):
            self.assertEqual(scan(), 2)
            self.assertEqual(scan(), 0)
            for user in self.owners:
                self.client.force_login(user)
                page = self.client.get("/inbox/")
                self.assertEqual([n.kind for n in page.context["notices"]], ["due"])
                self.assertEqual(page.context["unread"], 1)

    def test_editor_diff_after_revocation(self):
        self.revoke()
        b = self.publish(self.b, 2100)
        self.client.force_login(self.editor)
        url = "admin:catalog_observation_change"
        page = self.client.get(reverse(url, args=[b.pk]))
        self.assertNotContains(page, "3517")
        self.assertNotContains(page, "Учебное основание А")
        self.assertIn(self.client.get(reverse(url, args=[self.a2.pk])).status_code, [403, 404])

    def test_both_sides_and_legacy_provenance(self):
        b = self.publish(self.b, 3700)
        self.assertEqual(scan(), 4)
        self.revoke()
        for owner in self.owners:
            self.client.force_login(owner)
            events = self.notices(owner).filter(version=b.decision.version)
            rate = events.get(kind="rate")
            self.assertEqual(rate.previous_version, self.a2.decision.version)
            page = self.client.get("/inbox/")
            self.assertEqual([n.kind for n in page.context["notices"]], ["gain"])
            self.assertEqual(page.context["unread"], 1)
            self.assertEqual(self.client.post(reverse("mark_read", args=[rate.pk])).status_code, 404)
        self.publish(self.b, 3800)
        scan()
        Notice.objects.filter(previous_bp=3700).update(previous_version=None)
        self.assertNotContains(self.client.get("/inbox/"), "37%")
        self.assertEqual(self.client.get("/inbox/").context["unread"], 2)

    def test_independent_import_history_and_editor(self):
        set_right(self.editor, self.a, Op.MANUAL)
        set_right(self.editor, self.a, Op.UPLOAD)
        self.client.force_login(self.owners[0])
        self.assertEqual(len(self.client.get("/inbox/").context["notices"]), 2)
        set_right(self.editor, self.a, Op.EDITOR)
        self.assertEqual(len(self.client.get("/inbox/").context["notices"]), 2)
        self.client.force_login(self.editor)
        self.assertEqual(self.client.get(reverse(
            "admin:catalog_observation_change", args=[self.a2.pk])).status_code, 403)
        for model in ("observation", "version", "decision"):
            page = self.client.get(reverse(f"admin:catalog_{model}_changelist"))
            self.assertEqual(page.context["cl"].result_count, 0)
        set_right(self.editor, self.a, Op.EDITOR, True, prior=True)
        set_right(self.editor, self.a, Op.MANUAL, True)
        set_right(self.editor, self.a, Op.HISTORY)
        self.client.force_login(self.owners[0])
        self.assertEqual(self.client.get("/inbox/").context["unread"], 0)
        self.assertContains(self.client.get("/"), "35,17%")
        self.publish(self.a, 3800)
        self.assertEqual(scan(), 0)

    def test_pause_allowed_and_revoked(self):
        first, second = self.owners
        Profile.objects.update(monitor=False)
        self.publish(self.b, 2050)
        self.publish(self.b, 2150)
        self.assertEqual(scan(), 0)
        Profile.objects.filter(owner=first).update(monitor=True)
        self.assertEqual(scan(), 1)
        self.assertEqual(self.notices(first).latest("pk").previous_bp, 3517)
        self.revoke()
        Profile.objects.filter(owner=second).update(monitor=True)
        self.assertEqual(scan(), 0)
        self.assertFalse(self.notices(second).filter(previous_bp=3517).exists())
        self.publish(self.b, 2250)
        self.assertEqual(scan(), 2)
        self.assertEqual(scan(), 0)
        for user in self.owners:
            self.assertEqual(self.notices(user).latest("pk").previous_bp, 2150)

    def test_distinct_time_boundaries(self):
        from apps.catalog.services import current_version
        now = self.a2.observed_at + timedelta(hours=36)
        Observation.objects.filter(pk=self.a2.pk).update(observed_at=now - timedelta(hours=36))
        before = now - timedelta(seconds=1)
        self.assertEqual(current_version(self.base.product, before).rate_bp, 3517)
        with self.assertRaisesRegex(ValidationError, "свежая"):
            current_version(self.base.product, now)
        self.client.force_login(self.owners[0])
        with patch("django.utils.timezone.now", return_value=now):
            self.assertEqual(len(self.client.get("/inbox/").context["notices"]), 2)
        set_right(self.editor, self.a, Op.DISPLAY, True, prior=True, until=now)
        with patch("django.utils.timezone.now", return_value=before):
            self.assertEqual(len(self.client.get("/inbox/").context["notices"]), 2)
        with patch("django.utils.timezone.now", return_value=now):
            self.assertFalse(self.client.get("/inbox/").context["notices"])

    def test_until_excludes_last_day_but_not_licensed_history(self):
        from apps.catalog.services import current_version
        now = timezone.now()
        tomorrow = timezone.localdate(now) + timedelta(days=1)
        raw = self.base.raw.replace(self.base.terms["until"], tomorrow.isoformat())
        doc = observe(self.base.product, self.b, raw)
        review(self.editor, doc, True, "Короткое окно")
        self.assertEqual(scan(), 2)
        self.assertEqual(current_version(self.base.product, timezone.now()).rate_bp, 1800)
        with self.assertRaisesRegex(ValidationError, "истёк"):
            current_version(self.base.product, now + timedelta(days=1))
        self.client.force_login(self.owners[0])
        with patch("django.utils.timezone.now", return_value=now + timedelta(days=1)):
            self.assertEqual(len(self.client.get("/inbox/").context["notices"]), 3)

    def test_forbidden_document_is_not_parsed(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        set_right(self.editor, self.a, Op.MANUAL)
        set_right(self.editor, self.a, Op.UPLOAD)
        self.client.force_login(self.editor)
        with patch("apps.catalog.ai01.forms.read_upload") as parse:
            self.client.post(reverse("admin:catalog_document"), {
                "source": self.a.pk, "product": self.base.product_id,
                "document": SimpleUploadedFile("file.txt", b"invalid"),
                "result": SimpleUploadedFile("result.json", b"{}"),
            })
            parse.assert_not_called()

    def race(self, revoke_first):
        """Дожидаемся фактического ожидания блокировки в PostgreSQL."""
        import time
        from concurrent.futures import ThreadPoolExecutor
        from queue import Queue

        from django.db import connection, connections, transaction
        from apps.catalog.monitor import check_profile

        self.publish(self.b, 2300)
        owner = self.owners[0]
        profile_id = owner.profile.pk
        ready = Queue()

        def revoke():
            return self.revoke()

        def check():
            return check_profile(profile_id)

        def second():
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SET lock_timeout = '8s'")
                    cursor.execute("SELECT pg_backend_pid()")
                    ready.put(cursor.fetchone()[0])
                return (check if revoke_first else revoke)()
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=1) as pool:
            with transaction.atomic():
                (revoke if revoke_first else check)()
                future = pool.submit(second)
                pid = ready.get(timeout=4)
                deadline = time.monotonic() + 5
                with connection.cursor() as cursor:
                    while time.monotonic() < deadline:
                        cursor.execute("SELECT pg_backend_pid() = ANY(pg_blocking_pids(%s))", [pid])
                        if cursor.fetchone()[0]:
                            break
                        time.sleep(0.01)
                    else:
                        self.fail("Нет ожидаемой блокировки PostgreSQL")
            future.result(timeout=5)
        self.assertEqual(self.notices(owner).filter(previous_bp=3517).exists(), not revoke_first)
        self.client.force_login(owner)
        self.assertEqual(self.client.get("/inbox/").context["unread"], 0)

    def test_revoke_commits_first(self):
        self.race(True)

    def test_event_commits_first(self):
        self.race(False)

    def test_expired_reminder_has_no_dead_link(self):
        self.revoke()
        today = timezone.localdate()
        Contract.objects.update(maturity=today + timedelta(days=1))
        self.assertEqual(scan(), 2)
        self.client.force_login(self.owners[0])
        with patch("django.utils.timezone.now", return_value=timezone.now() + timedelta(days=2)):
            page = self.client.get("/inbox/")
            self.assertContains(page, "Указанный срок закончился")
            self.assertNotContains(page, "/compare/")

    def test_editor_permission_removed_before_approval(self):
        doc = observe(self.base.product, self.b, self.base.raw)
        set_right(self.editor, self.b, Op.EDITOR)
        with self.assertRaises(ValidationError):
            review(self.editor, doc, True, "Проверка")
        self.client.force_login(self.editor)
        self.assertEqual(self.client.get(reverse(
            "admin:catalog_observation_change", args=[doc.pk])).status_code, 403)
