import json
from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection, transaction
from django.test import TransactionTestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.catalog.inventory import inventory
from apps.catalog.models import Contract, Notice, Observation, Profile, Source
from apps.catalog.monitor import scan
from apps.catalog.permissions import Op, grant_demo
from apps.catalog.services import observe, review
from .rights import set_right


class InventoryTests(TransactionTestCase):
    def setUp(self):
        self.editor = get_user_model().objects.create_superuser("secret-editor")
        for i in range(2):
            user = get_user_model().objects.create_user(f"secret-owner{i}")
            call_command("demo", user.username, stdout=StringIO())
            Profile.objects.create(owner=user, monitor=True, reminders=True)
        self.doc = Observation.objects.get()
        self.a = self.doc.source
        self.b = Source.objects.create(name="secret-other")
        grant_demo(self.b, timezone.now() + timedelta(days=30))
        review(self.editor, self.doc, True, "secret-reason")
        scan()
        self.a2 = self.publish(self.a, 3517)
        scan()
        Notice.objects.filter(kind="rate").update(read=True)
        Contract.objects.update(maturity=timezone.localdate() + timedelta(days=14))
        scan()

    def publish(self, source, rate):
        doc = observe(self.doc.product, source, self.doc.raw.replace("1800", str(rate)))
        review(self.editor, doc, True, "secret-reason")
        return doc

    def report(self, *args):
        out = StringIO()
        call_command("source_inventory", "--source", str(self.a.pk), *args, stdout=out)
        return out.getvalue()

    def snapshot(self):
        # Проверяем на синтетике все столбцы каталога, включая настройки и отметки.
        return {m: list(m.objects.order_by("pk").values_list())
                for m in apps.get_app_config("catalog").get_models()}

    def test_transition_repeat_read_only_and_independent_records(self):
        set_right(self.editor, self.a, Op.DISPLAY)
        self.publish(self.b, 2100)
        scan()
        self.publish(self.b, 2300)
        scan()
        before = self.snapshot()
        with CaptureQueriesContext(connection) as log, patch("django.db.transaction.on_commit") as enqueue:
            text = self.report()
            self.assertEqual(text, self.report())
            enqueue.assert_not_called()
        statements = [q["sql"] for q in log]
        self.assertEqual(statements.count("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"), 2)
        for sql in statements:
            self.assertTrue(sql.startswith(("BEGIN", "SET TRANSACTION", "SELECT", "COMMIT")), sql)
        self.assertEqual(before, self.snapshot())
        self.assertEqual(scan(), 0)
        for token in ("secret-", self.doc.digest, "3517", "Без бонусов", self.a.name):
            self.assertNotIn(token, text)
        data = json.loads(text)
        self.assertEqual(data["permissions"]["display"]["status"], "отозвано")
        self.assertEqual(data["permissions"]["raw"]["covered"], 2)
        for name, count in {"Observation": 2, "Version": 2, "Watch": 0,
                            "Notice.rate": 2, "Notice.read": 2, "Notice.previous_version": 2,
                            "Notice.gain": 2, "Notice.delta_kop": 2, "Notice.unread": 2,
                            "Notice": 4}.items():
            self.assertEqual(data["included"][name]["count"], count, name)
        for name in ("Watch.other", "Observation.other_source", "Profile", "Contract",
                     "Notice.due", "MaturityEvent"):
            self.assertEqual(data["excluded"][name]["count"], 2, name)
        self.assertEqual(data["excluded"]["Notice.other"]["count"], 2)
        self.assertTrue(all(row["reason"] for key in ("included", "excluded")
                            for row in data[key].values()))
        self.assertTrue(data["unknown"]["unchecked"])

    def test_revision_both_links_legacy_and_wrong_source(self):
        self.publish(self.b, 2100)
        scan()
        # Один переход между источниками теряет доказуемую прежнюю ссылку.
        cross = Notice.objects.filter(kind="rate", previous_version=self.a2.decision.version)
        self.assertEqual(cross.count(), 2)
        item = cross.first()
        item.previous_version = None
        item.save(update_fields=["previous_version"])
        Notice.objects.create(contract=item.contract, kind="rate", key="secret-legacy",
                              previous_bp=3517, horizon=timezone.localdate())
        before = self.snapshot()
        data = json.loads(self.report("--observation", str(self.a2.pk)))
        rows = data["included"]
        self.assertEqual(rows["Observation"]["count"], 1)
        self.assertEqual(rows["Notice.previous_version"]["count"], 1)
        self.assertEqual(rows["Notice"]["count"], rows["Notice.version"]["count"] + 1)
        self.assertEqual(data["unknown"]["legacy_rate_same_product"], 1)
        self.assertEqual(data["unknown"]["legacy_rate_without_version_global"], 1)
        self.assertEqual(data["excluded"]["Observation.same_source"]["count"], 1)
        with self.assertRaises(CommandError):
            self.report("--observation", str(Observation.objects.get(source=self.b).pk))
        with self.assertRaises(ValueError):
            inventory(-1)
        with transaction.atomic(), self.assertRaises(RuntimeError):
            inventory(self.a.pk)
        self.assertEqual(before, self.snapshot())

    def test_expiry_regrant_and_single_operation(self):
        end = timezone.now() + timedelta(minutes=1)
        set_right(self.editor, self.a, Op.ARCHIVE, True, prior=True, until=end)
        before = self.snapshot()
        with patch("apps.catalog.inventory.timezone.now", return_value=end):
            data = inventory(self.a.pk)
            self.assertEqual(data, inventory(self.a.pk))
        self.assertEqual(before, self.snapshot())
        self.assertEqual(data["permissions"]["archive"]["status"], "истекло")
        self.assertEqual(data["permissions"]["raw"]["covered"], 2)
        self.assertEqual(data["included"]["Watch"]["count"], 2)
        set_right(self.editor, self.a, Op.ARCHIVE, True)
        self.assertEqual(inventory(self.a.pk)["permissions"]["archive"]["covered"], 0)

    def test_empty_and_document_categories(self):
        self.assertEqual(inventory(self.b.pk)["included"]["Observation"]["count"], 0)
        doc = Observation.objects.create(source=self.b, product=self.doc.product, raw="secret-body",
            digest="secret-digest", terms={}, evidence={"lines": ["secret-line"], "reply": {"secret": 1}})
        data = inventory(self.b.pk, doc.pk)
        self.assertNotIn("secret", json.dumps(data))
        for name in ("raw", "digest", "evidence", "evidence.lines", "evidence.reply"):
            self.assertEqual(data["included"][name]["count"], 1)
        self.assertEqual(data["included"]["Decision"]["count"], 0)
