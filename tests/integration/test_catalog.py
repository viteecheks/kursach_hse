import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from io import StringIO
from threading import Barrier
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management import call_command
from django.db import connection, connections
from django.test import TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from .rights import Op, set_right, expire_now
from apps.catalog.models import Contract, Decision, Observation, Product, Version
from apps.catalog.services import calculate, observe, remind, review


class CatalogTests(TransactionTestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("editor", is_staff=True)
        self.manager = get_user_model().objects.create_superuser("manager")
        self.user.user_permissions.add(*Permission.objects.filter(
            content_type__app_label="catalog",
            codename__in=["view_observation", "add_observation", "review_tariff"],
        ))
        call_command("demo", "editor", stdout=StringIO())
        self.doc = Observation.objects.get()
        self.product = self.doc.product
        self.source = self.doc.source
        self.contract = Contract.objects.get()
        self.today = timezone.localdate()
        self.url = reverse("admin:catalog_observation_change", args=[self.doc.pk])
        self.client.force_login(self.user)

    def approve(self, doc=None):
        return review(self.user, doc or self.doc, True, "Проверено")

    def test_admin_to_page_and_owner(self):
        self.assertContains(self.client.get("/"), "не подтверждена")
        self.assertContains(self.client.get(self.url), "Подтвердить")
        response = self.client.post(self.url, {
            "action": "approve", "digest": self.doc.digest, "reason": "Проверено",
        }, follow=True)
        self.assertContains(response, "Подтверждено")
        page = self.client.get("/").content.decode().replace("\xa0", "")
        for value in ("7890,41", "4438,36", "-3452,05"):
            self.assertIn(value, page)
        self.client.force_login(get_user_model().objects.create_user("other"))
        self.assertNotContains(self.client.get("/"), "3452")
        self.assertContains(self.client.get("/"), "нужны действующий")

    def test_admin_import_reject_and_stale(self):
        changed = self.doc.raw.replace("1800", "1300")
        response = self.client.post(reverse("admin:catalog_import"), {
            "raw": changed, "product": self.product.pk, "source": self.source.pk,
        }, follow=True)
        self.assertContains(response, "1300")
        with self.assertRaises(ValidationError):
            self.approve()
        new = Observation.objects.latest("pk")
        self.client.post(reverse("admin:catalog_observation_change", args=[new.pk]),
                         {"action": "reject", "digest": new.digest, "reason": "Ошибка"})
        self.assertFalse(Decision.objects.get().accepted)
        self.assertFalse(Version.objects.exists())

    def test_two_products_new_rate_and_replay(self):
        self.approve()
        changed = self.doc.raw.replace("1800", "1300")
        new = observe(self.product, self.source, changed)
        self.assertEqual(new, observe(self.product, self.source, changed))
        self.approve(new)
        with self.assertRaises(ValidationError):
            self.approve(new)
        other = Product.objects.create(bank="Второй", name="Пример")
        self.approve(observe(other, self.source, changed.replace(str(self.product), str(other))))
        self.assertEqual(Version.objects.count(), 3)
        self.contract.refresh_from_db()
        self.assertEqual(self.contract.rate_bp, 1600)
        version, result = calculate(self.contract, self.product)
        self.assertEqual(version.rate_bp, 1300)
        self.assertEqual(result.keep_interest_kop, 789041)

    def test_rights_and_revocation(self):
        stranger = get_user_model().objects.create_user("stranger", is_staff=True)
        with self.assertRaises(PermissionDenied):
            review(stranger, self.doc, True, "x")
        self.client.force_login(stranger)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        set_right(self.manager, self.source, Op.DISPLAY)
        with self.assertRaises(ValidationError):
            self.approve()
        set_right(self.manager, self.source, Op.DISPLAY, True, prior=True)
        self.approve()
        expire_now(self.source)
        with self.assertRaises(ValidationError):
            calculate(self.contract, self.product)
        with self.assertRaises(ValidationError):
            observe(self.product, self.source, self.doc.raw)

    def test_bad_evidence_and_bonus(self):
        Observation.objects.update(evidence={})
        with self.assertRaises(ValidationError):
            self.approve()
        with self.assertRaises(ValidationError):
            observe(self.product, self.source, self.doc.raw.split("note=")[0])
        promo = observe(self.product, self.source, self.doc.raw.replace("Без бонусов", "Бонус"))
        with self.assertRaisesRegex(ValidationError, "бонус"):
            self.approve(promo)
        self.assertContains(self.client.get("/"), "сноска")
        self.assertFalse(Decision.objects.exists())

    def test_freshness_and_future(self):
        Observation.objects.update(observed_at=timezone.now() - timedelta(hours=37))
        with self.assertRaises(ValidationError):
            self.approve()
        future = observe(self.product, self.source, self.doc.raw.replace(
            str(self.today), str(self.today + timedelta(days=1))))
        self.approve(future)
        with self.assertRaises(ValidationError):
            calculate(self.contract, self.product)

    def test_rollback(self):
        with patch.object(Version.objects, "create", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                self.approve()
        self.assertFalse(Decision.objects.exists())
        self.approve()

    def test_concurrent_review(self):
        barrier = Barrier(2)

        def approve(_):
            try:
                user = get_user_model().objects.get(pk=self.user.pk)
                barrier.wait(timeout=5)
                review(user, self.doc, True, "ok")
                return True
            except ValidationError:
                return False
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sum(pool.map(approve, range(2))), 1)
        self.assertEqual(Version.objects.count(), 1)
        self.assertEqual(Decision.objects.count(), 1)

    def test_restart_and_event(self):
        self.approve()
        self.assertTrue(remind(self.contract.pk, self.contract.maturity - timedelta(days=14)))
        name = connection.settings_dict["NAME"]
        code = """
from apps.catalog.services import *
c = Contract.objects.get()
print(calculate(c, c.product)[1].delta_kop, remind(c.pk, c.maturity - timedelta(days=14)))
"""
        out = subprocess.check_output(
            [sys.executable, "manage.py", "shell", "-c", code],
            env=dict(os.environ, PGDATABASE=name), timeout=15, text=True,
        )
        self.assertIn("-345205 False", out)

    def test_pending_today_not_masked_by_future(self):
        self.approve()
        observe(self.product, self.source, self.doc.raw.replace("1800", "2000"))
        future = observe(self.product, self.source, self.doc.raw.replace(
            str(self.today), str(self.today + timedelta(days=1))))
        self.approve(future)
        with self.assertRaisesRegex(ValidationError, "не подтверждена"):
            calculate(self.contract, self.product)

    def test_until_exclusive_and_import_denied(self):
        expired = self.doc.raw.replace(str(self.today + timedelta(days=30)), str(self.today))
        expired = expired.replace(f"effective={self.today}", f"effective={self.today - timedelta(days=1)}")
        with self.assertRaisesRegex(ValidationError, "истёк"):
            self.approve(observe(self.product, self.source, expired))
        set_right(self.manager, self.source, Op.MANUAL)
        with self.assertRaises(ValidationError):
            observe(self.product, self.source, self.doc.raw)

    def test_line_endings_and_unknown_adapter(self):
        self.assertEqual(self.doc, observe(
            self.product, self.source, self.doc.raw.replace("\n", "\r\n")
        ))
        Observation.objects.update(terms={**self.doc.terms, "adapter": "unknown"})
        with self.assertRaisesRegex(ValidationError, "адаптера"):
            self.approve()
