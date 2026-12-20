from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from apps.catalog.models import Contract, Product, Source
from apps.catalog.services import observe
from apps.catalog.permissions import grant_demo


class Command(BaseCommand):
    help = "Создать учебный договор и кандидата без публикации"

    def add_arguments(self, parser):
        parser.add_argument("username")

    @transaction.atomic
    def handle(self, username, **options):
        owner = get_user_model().objects.get(username=username)
        today = timezone.localdate()
        source, created = Source.objects.get_or_create(name="Локальная синтетика")
        if created:
            grant_demo(source, timezone.now() + timedelta(days=30))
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
