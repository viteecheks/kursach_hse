from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from apps.catalog.access import visible_notices
from apps.catalog.models import Observation, Profile, Source, SourcePermission, Version
from apps.catalog.monitor import scan
from apps.catalog.permissions import Op, SourceDenied, grants, require
from apps.catalog.services import current_version, observe, review

from .rights import set_right


class RegisterTests(TransactionTestCase):
    def setUp(self):
        self.manager = get_user_model().objects.create_superuser("manager")
        self.user = get_user_model().objects.create_user("editor", is_staff=True)
        self.user.user_permissions.add(Permission.objects.get(codename="review_tariff"))
        call_command("demo", "editor", stdout=StringIO())
        self.doc = Observation.objects.get()
        self.s = self.doc.source
        self.product = self.doc.product
        self.new = Source.objects.create(name="Новый источник")

    def test_new_source_closed_even_for_one_action(self):
        for operation in Op:
            with self.assertRaises(SourceDenied):
                require(self.new, timezone.now(), [operation])
        for op in (Op.BACKUP, Op.RESTORE, Op.EXTERNAL, Op.TRAIN):
            self.assertFalse(grants(timezone.now()).filter(source=self.s, operation=op).exists())
        set_right(self.manager, self.new, Op.RAW, True)
        with self.assertRaises(SourceDenied):
            observe(self.product, self.new, self.doc.raw)

    def test_schedule_expiry_and_no_fallback(self):
        start = timezone.now() + timedelta(days=1)
        end = start + timedelta(hours=1)
        set_right(self.manager, self.s, Op.DISPLAY, True, start=start, until=end)
        require(self.s, start - timedelta(seconds=1), [Op.DISPLAY], self.doc.observed_at)
        require(self.s, start, [Op.DISPLAY])
        require(self.s, end - timedelta(microseconds=1), [Op.DISPLAY])
        with self.assertRaises(SourceDenied):
            require(self.s, end, [Op.DISPLAY])
        require(self.s, end, [Op.EDITOR])

    def test_revocation_cancels_scheduled_grant(self):
        start = timezone.now() + timedelta(hours=1)
        set_right(self.manager, self.new, Op.BACKUP, True, start=start)
        set_right(self.manager, self.new, Op.BACKUP)
        with self.assertRaises(SourceDenied):
            require(self.new, start, [Op.BACKUP])
        set_right(self.manager, self.s, Op.LOCAL, start=start)
        require(self.s, timezone.now(), [Op.LOCAL])
        with self.assertRaises(SourceDenied):
            require(self.s, start, [Op.LOCAL])

    def test_access_to_prior_data_needs_explicit_grant(self):
        review(self.user, self.doc, True, "Проверено")
        Profile.objects.create(owner=self.user, monitor=True)
        scan()
        item = observe(self.product, self.s, self.doc.raw.replace("1800", "3500"))
        review(self.user, item, True, "Проверено")
        self.assertEqual(scan(), 2)
        set_right(self.manager, self.s, Op.HISTORY)
        set_right(self.manager, self.s, Op.HISTORY, True)
        self.assertFalse(visible_notices(self.user, timezone.now()).exists())
        set_right(self.manager, self.s, Op.HISTORY, True, prior=True)
        self.assertEqual(visible_notices(self.user, timezone.now()).count(), 2)
        self.assertEqual(scan(), 0)

    def test_publication_and_calculation_are_independent(self):
        set_right(self.manager, self.s, Op.PUBLISH)
        with self.assertRaises(SourceDenied):
            review(self.user, self.doc, True, "Проверено")
        self.assertFalse(Version.objects.exists())
        set_right(self.manager, self.s, Op.PUBLISH, True, prior=True)
        review(self.user, self.doc, True, "Проверено")
        set_right(self.manager, self.s, Op.MANUAL)
        set_right(self.manager, self.s, Op.UPLOAD)
        self.assertEqual(current_version(self.product, timezone.now()).rate_bp, 1800)
        set_right(self.manager, self.s, Op.COMPARE)
        with self.assertRaises(SourceDenied):
            current_version(self.product, timezone.now())

    def test_storage_and_parsing_fail_closed(self):
        for op in (Op.LOCAL, Op.RAW, Op.EVIDENCE, Op.ARCHIVE):
            with self.subTest(operation=op):
                set_right(self.manager, self.s, op)
                with patch("apps.catalog.adapters.LocalFixed.normalize") as parse:
                    with self.assertRaises(SourceDenied):
                        observe(self.product, self.s, self.doc.raw)
                    parse.assert_not_called()
                set_right(self.manager, self.s, op, True, prior=True)
        self.assertEqual(Observation.objects.count(), 1)

    def test_result_must_be_permitted_before_file_parsing(self):
        self.client.force_login(self.manager)
        for op in (Op.RESULT, Op.IMPORT_RESULT):
            set_right(self.manager, self.s, op)
            with patch("apps.catalog.ai01.forms.read_upload") as parse:
                response = self.client.post(reverse("admin:catalog_document"), {
                    "product": self.product.pk, "source": self.s.pk,
                    "effective": timezone.localdate(), "until": timezone.localdate() + timedelta(days=1),
                    "synthetic": "on", "document": SimpleUploadedFile("a.txt", b"doc"),
                    "result": SimpleUploadedFile("a.json", b"{}"),
                })
                self.assertContains(response, "Источник не разрешён")
                parse.assert_not_called()
            set_right(self.manager, self.s, op, True)

    def test_immutable_even_via_queryset(self):
        entry = set_right(self.manager, self.new, Op.DISPLAY, True)
        with self.assertRaises(IntegrityError), transaction.atomic():
            SourcePermission.objects.filter(pk=entry.pk).update(basis="Другое")
        with self.assertRaises(IntegrityError), transaction.atomic():
            SourcePermission.objects.filter(pk=entry.pk).delete()
        entry.refresh_from_db()
        self.assertEqual(entry.actor, self.manager)
        self.assertEqual(entry.basis, "Учебная проверка")

    def test_admin_role_and_log(self):
        add = reverse("admin:catalog_sourcepermission_add")
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(add).status_code, 403)
        with self.assertRaises(PermissionDenied):
            set_right(self.user, self.new, Op.EDITOR, True)
        self.client.force_login(self.manager)
        now = timezone.localtime()
        data = dict(source=self.new.pk, operation=Op.EDITOR.value,
                    starts_at_0=now.date(), starts_at_1="00:00:00",
                    ends_at_0=now.date()+timedelta(days=1), ends_at_1="00:00:00",
                    granted="on", basis="Основание проверки", actor=self.user.pk)
        page = self.client.post(add, data, follow=True)
        self.assertContains(page, "Разрешено сейчас")
        entry = self.new.permissions.get()
        self.assertEqual(entry.actor, self.manager)
        self.assertEqual(self.client.post(reverse(
            "admin:catalog_sourcepermission_change", args=[entry.pk]), data).status_code, 403)
        self.assertEqual(self.client.get(reverse(
            "admin:catalog_sourcepermission_delete", args=[entry.pk])).status_code, 403)
        set_right(self.manager, self.new, Op.EDITOR)
        self.assertEqual(self.new.permissions.count(), 2)
        self.assertFalse(grants(timezone.now()).filter(source=self.new).exists())

    def test_invalid_dates_basis_and_operation(self):
        with self.assertRaises(ValidationError):
            set_right(self.manager, self.s, Op.DISPLAY, True, until=timezone.now()-timedelta(days=1))
        with self.assertRaises(ValidationError):
            set_right(self.manager, self.s, Op.DISPLAY, prior=True)
        with self.assertRaises(ValidationError):
            set_right(self.manager, self.s, "unknown")
        with self.assertRaises(ValidationError):
            SourcePermission(source=self.s, operation=Op.DISPLAY, basis="  ").full_clean()


    def test_new_grant_does_not_reuse_inaccessible_duplicate(self):
        set_right(self.manager, self.s, Op.MANUAL)
        set_right(self.manager, self.s, Op.MANUAL, True)
        fresh = observe(self.product, self.s, self.doc.raw)
        self.assertNotEqual(fresh, self.doc)
        self.assertEqual(observe(self.product, self.s, self.doc.raw), fresh)

    def test_saved_answer_requires_permission_before_cache_access(self):
        from apps.catalog.ai01.documents import inputs

        self.client.force_login(self.manager)
        set_right(self.manager, self.s, Op.RESULT)
        lines = next(iter(inputs()[0]))
        with patch("apps.catalog.ai01.documents.corpus") as cache:
            response = self.client.post(reverse("admin:catalog_document"), {
                "product": self.product.pk, "source": self.s.pk,
                "effective": timezone.localdate(), "until": timezone.localdate() + timedelta(days=1),
                "synthetic": "on", "document": SimpleUploadedFile("a.txt", "\n".join(lines).encode()),
            })
            self.assertContains(response, "Источник не разрешён")
            cache.assert_not_called()


class RegisterUpgradeTests(TransactionTestCase):
    def test_upgrade_keeps_snapshot_and_only_grants_known_demo(self):
        from django.db import connection
        from django.db.migrations.executor import MigrationExecutor

        # Отдельная схема вместе с таблицей django_migrations откатывается целиком.
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute("CREATE SCHEMA test_register_upgrade")
            cursor.execute("SET LOCAL search_path TO test_register_upgrade")
            old = [("catalog", "0003_notice_provenance")]
            executor = MigrationExecutor(connection)
            executor.migrate(old)
            legacy = executor.loader.project_state(old).apps.get_model("catalog", "Source")
            end = timezone.now() + timedelta(days=2)
            for name in ("Локальная синтетика", "Другой учебный источник"):
                legacy.objects.create(
                    name=name, basis="Собственный учебный текст, только локальный стенд",
                    allow_import=True, allow_display=True, allow_editor=True,
                    allow_history=True, expires_at=end,
                )
            MigrationExecutor(connection).migrate([("catalog", "0004_permission_register")])
            other = Source.objects.get(name="Другой учебный источник")
            self.assertTrue(other.legacy_policy["allow_display"])
            self.assertFalse(other.permissions.exists())
            demo = Source.objects.get(name="Локальная синтетика")
            self.assertEqual(demo.permissions.filter(ends_at=end, include_prior=True).count(), 13)
            self.assertFalse(demo.permissions.filter(operation=Op.EXTERNAL).exists())
            transaction.set_rollback(True)
