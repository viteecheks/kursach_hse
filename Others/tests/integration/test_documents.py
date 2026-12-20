import json
import os
import subprocess
import sys
from datetime import timedelta
from io import StringIO
from pathlib import Path

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import connection
from django.test import SimpleTestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from apps.catalog.ai01.adapter import AI01, envelope
from apps.catalog.ai01.documents import ROOT
from .rights import Op, set_right
from apps.catalog.models import Decision, Notice, Observation, Profile, Version
from apps.catalog.services import review

SAMPLES = Path(__file__).resolve().parents[1] / "fixtures" / "ai01"


def fixture(name):
    return (SAMPLES / name).read_bytes()


def json_bytes(data):
    return json.dumps(data, ensure_ascii=False).encode()


class ProtocolTests(SimpleTestCase):
    def test_frozen_examples(self):
        report = json.loads((ROOT / "results.json").read_text())
        schema = json.loads((ROOT / "schema.json").read_text())
        day = timezone.localdate()
        count = 0
        for split in ("dev", "check"):
            for name, lines in json.loads((ROOT / f"{split}.json").read_text()).items():
                with self.subTest(name=name):
                    e = AI01().normalize(envelope("demo", lines, day, day + timedelta(days=1))).evidence
                    self.assertEqual(set(e["rules"]), set(schema["required"]))
                    self.assertEqual(e["rules"], report[split]["rules"]["predictions"][name]["candidate"])
                    expected = report[split]["dolphin"]["predictions"][name]
                    self.assertEqual(e["reply"]["candidate"], expected["candidate"])
                    self.assertEqual(e["reply"]["rejected"], expected["rejected"])
                    self.assertTrue(e["issues"])
                    count += 1
        self.assertEqual(count, 14)


class DocumentTests(TransactionTestCase):
    def setUp(self):
        self.reader = get_user_model().objects.create_user("reader")
        self.manager = get_user_model().objects.create_superuser("manager")
        self.editor = get_user_model().objects.create_user("editor", is_staff=True)
        self.editor.user_permissions.add(*Permission.objects.filter(
            content_type__app_label="catalog",
            codename__in=["view_observation", "add_observation", "review_tariff"],
        ))
        call_command("demo", "reader", stdout=StringIO())
        self.base = Observation.objects.get()
        self.today = timezone.localdate()
        self.url = reverse("admin:catalog_document")
        self.client.force_login(self.editor)

    def upload(self, body, name="tariff.txt", result=None):
        data = dict(product=self.base.product_id, source=self.base.source_id,
                    effective=self.today, until=self.today + timedelta(days=5), synthetic="on",
                    document=SimpleUploadedFile(name, body))
        if result is not None:
            data["result"] = SimpleUploadedFile("result.json", result)
        return self.client.post(self.url, data, follow=True)

    def decide(self, item, action="approve"):
        return self.client.post(reverse("admin:catalog_observation_change", args=[item.pk]),
                                dict(action=action, reason="Сверены цитаты", digest=item.digest),
                                follow=True)

    def test_exact_replay_and_conflict(self):
        raw = fixture("conflict.json")
        page = self.upload(raw, "tariff.json")
        self.assertContains(page, "Dolphin · ИИ 01 · c5")
        self.assertContains(page, "* Ставка 8,5%")
        self.assertContains(page, "Противоречие")
        self.assertNotContains(page, 'value="approve"')
        item = Observation.objects.latest("pk")
        self.assertContains(self.decide(item), "Противоречие")
        self.assertFalse(Decision.objects.exists())
        self.assertContains(self.decide(item, "reject"), "Сверены цитаты")
        self.assertFalse(Decision.objects.get().accepted)
        self.assertFalse(Version.objects.exists())
        lines = json.loads(raw)
        lines[1] += " "
        changed = self.upload(json_bytes(lines), "tariff.json")
        self.assertContains(changed, "Ответа модели нет")
        self.assertNotContains(changed, "Dolphin")

    def test_model_missed_conflict(self):
        lines = json.loads((ROOT / "check.json").read_text())["c9"]
        page = self.upload(json_bytes(lines), "tariff.json")
        self.assertContains(page, "Расхождение")
        self.assertContains(page, "Противоречие")
        item = Observation.objects.latest("pk")
        self.assertEqual(item.evidence["rules"]["bonus_bp"]["status"], "conflict")
        with self.assertRaises(ValidationError):
            review(self.editor, item, True, "ОК")

    def test_import_after_upload_keeps_history(self):
        raw = fixture("fixed-35.txt")
        self.assertContains(self.upload(raw), "Ответа модели нет")
        before = Observation.objects.latest("pk")
        result = fixture("sample-result.json")
        page = self.upload(raw, result=result)
        self.assertContains(page, "Импорт JSON")
        self.assertContains(page, "Ставка 35%")
        self.assertFalse(Version.objects.exists())
        self.upload(raw.replace(b"\n", b"\r\n"), result=result)
        self.assertEqual(Observation.objects.count(), 3)
        self.decide(before)
        self.assertFalse(Decision.objects.exists())
        current = Observation.objects.latest("pk")
        self.decide(current)
        self.decide(current)
        self.assertEqual(Version.objects.get().rate_bp, 3500)
        self.assertEqual(Decision.objects.get().editor, self.editor)

    def test_import_wrong_hash_quote_type_and_index(self):
        raw = fixture("fixed-35.txt")
        obj = json.loads(fixture("sample-result.json"))
        self.upload(fixture("fixed-18.txt"), result=json_bytes(obj))
        for key, value in [("quote", "Ставка 36%"), ("value", 3400), ("line", 7), ("line", True)]:
            obj = json.loads(fixture("sample-result.json"))
            obj["candidate"]["rate_bp"]["evidence"][0][key] = value
            self.assertContains(self.upload(raw, result=json_bytes(obj)), "Неверная схема")
        for invalid in (b"null", b"[]", b"{}", b'{"a": 1, "a": 2}', b"[" * 2000):
            self.upload(raw, result=invalid)
        self.assertEqual(Observation.objects.count(), 1)

    def test_disagreement_cannot_be_removed(self):
        obj = json.loads(fixture("sample-result.json"))
        obj["candidate"]["days"] = {"status": "missing", "evidence": []}
        raw = fixture("fixed-35.txt")
        self.assertContains(self.upload(raw, result=json_bytes(obj)), "Расхождение")
        self.assertContains(self.upload(raw), "уже сохранён")
        self.decide(Observation.objects.latest("pk"))
        self.assertFalse(Version.objects.exists())

    def test_file_limits(self):
        for name, raw in [
            ("x.pdf", b"%PDF"), ("x.txt", b""), ("x.txt", b"\xff"), ("x.txt", b"\x00zip"),
            ("x.txt", b"a" * 32769), ("x.txt", b"x\n" * 81), ("x.txt", b"x" * 321),
            ("x.json", b"{}"), ("x.json", b'["a",3]'), ("x.json", b'["\\u0000"]'),
        ]:
            with self.subTest(name=name):
                self.assertContains(self.upload(raw, name), "errorlist")
        self.assertEqual(self.upload(b"x" * 83000).status_code, 413)
        self.assertEqual(Observation.objects.count(), 1)

    def test_untrusted_html_and_tail(self):
        raw = fixture("fixed-35.txt").decode().replace("35%", "35% <script>alert(1)</script>")
        page = self.upload(raw.encode())
        self.assertNotContains(page, "<script>alert")
        self.assertContains(page, "&lt;script&gt;")
        self.assertContains(page, "Публикация заблокирована")
        self.decide(Observation.objects.latest("pk"))
        self.assertFalse(Version.objects.exists())

    def test_permissions(self):
        staff = get_user_model().objects.create_user("staff", is_staff=True)
        self.client.force_login(staff)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.upload(fixture("fixed-18.txt")).status_code, 403)
        staff.user_permissions.add(*Permission.objects.filter(
            content_type__app_label="catalog", codename__in=["view_observation", "add_observation"]))
        self.upload(fixture("fixed-18.txt"))
        self.assertEqual(self.decide(Observation.objects.latest("pk")).status_code, 403)
        self.assertFalse(Decision.objects.exists())
        set_right(self.manager, self.base.source, Op.UPLOAD)
        self.assertContains(self.upload(fixture("fixed-22.txt")), "не разрешён")

    def test_admin_to_worker_no_user_page(self):
        Profile.objects.create(owner=self.reader, monitor=True)

        def run_worker():
            return subprocess.check_output(
                [sys.executable, "manage.py", "monitor"], text=True, timeout=15,
                env=dict(os.environ, PGDATABASE=connection.settings_dict["NAME"]),
            )

        for rate, created in ((18, 0), (22, 1), (35, 2)):
            raw = fixture(f"fixed-{rate}.txt")
            result = fixture("sample-result.json") if rate == 35 else None
            self.upload(raw, result=result)
            self.assertIn("создано: 0", run_worker())
            item = Observation.objects.latest("pk")
            self.assertContains(self.decide(item), "Подтверждено")
            self.assertIn(f"создано: {created}", run_worker())
            self.upload(raw, result=result)
            self.assertIn("создано: 0", run_worker())
        self.assertEqual(Version.objects.count(), 3)
        self.assertEqual(Notice.objects.count(), 3)
        self.assertEqual(Notice.objects.get(kind="gain").delta_kop, 73973)
        self.client.force_login(self.reader)
        self.assertContains(self.client.get("/inbox/"), "739,73")

    def test_upload_initial_date(self):
        page = self.client.get(self.url)
        self.assertNotContains(page, "errorlist")
        self.assertContains(page, f'value="{self.today.isoformat()}"')
