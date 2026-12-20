from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from apps.catalog.models import Contract, Product, Source
from apps.catalog.services import observe


class Command(BaseCommand):
    help = "Создать учебный договор и кандидата без публикации"

    def add_arguments(self, parser):
        parser.add_argument("username")

    @transaction.atomic
    def handle(self, username, **options):
        owner = get_user_model().objects.get(username=username)
        today = timezone.localdate()
        source, _ = Source.objects.get_or_create(
            name="Локальная синтетика", defaults=dict(
                basis="Собственный учебный текст, только локальный стенд",
                allow_import=True, allow_display=True,
                expires_at=timezone.now() + timedelta(days=30),
            ),
        )
        product, _ = Product.objects.get_or_create(bank="Банк Пример", name="Фиксированный")
        Contract.objects.get_or_create(
            owner=owner, product=product, opened=today - timedelta(days=90),
            maturity=today + timedelta(days=90), principal_kop=10_000_000,
            rate_bp=1600, early_rate_bp=0,
        )
        raw = f"""product={product}
effective={today}
until={today + timedelta(days=30)}
days=90
rate_bp=1800
rules=RUB_FIXED_ACT365_END
note=Без бонусов и комиссий"""
        item = observe(product, source, raw)
        self.stdout.write(f"/admin/catalog/observation/{item.pk}/change/\n{raw}")
