"""Reproducible local catalog changes and failure for the blue dashboard."""
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.catalog.models import Product, Source
from apps.catalog.monitor import scan
from apps.catalog.services import SourceDenied, current_version, observe, review
from django.core.exceptions import ValidationError


class Command(BaseCommand):
    help = 'Run a synthetic catalog change, source timeout, or monitor check.'

    def add_arguments(self, parser):
        parser.add_argument('action', choices=['rate', 'fail', 'check'])
        parser.add_argument('--percent', type=int, choices=range(1, 31), metavar='1..30')

    def handle(self, action, percent, **options):
        if action == 'check':
            self.stdout.write(f'Новых событий: {scan()}')
            return
        product = Product.objects.filter(bank='Г', name='Вклад на 90 дней').first()
        if not product:
            raise CommandError('Сначала запустите blue_demo.')
        if action == 'fail':
            original = current_version
            def unavailable(item, now):
                if item.pk == product.pk:
                    raise TimeoutError('Учебный тайм-аут источника')
                return original(item, now)
            with patch('apps.catalog.monitor.current_version', side_effect=unavailable):
                self.stdout.write(f'Учебный сбой записан. Новых событий: {scan()}')
            return
        if percent is None:
            raise CommandError('Для rate укажите --percent, например 19.')
        try:
            current = current_version(product, timezone.now())
        except (ValidationError, SourceDenied):
            current = None
        if current and current.rate_bp == percent * 100:
            self.stdout.write('Ставка уже действует. Новая редакция не нужна.')
            return
        source = Source.objects.filter(name='Учебный каталог blue-demo').first()
        editor = get_user_model().objects.filter(username='blue_editor').first()
        if not source or not editor:
            raise CommandError('Сначала запустите blue_demo.')
        today = timezone.localdate()
        raw = (f'product={product}\neffective={today}\nuntil={today+timedelta(days=30)}\n'
               f'days=90\nrate_bp={percent*100}\nrules=RUB_FIXED_ACT365_END\nnote=Без бонусов и комиссий')
        try:
            review(editor, observe(product, source, raw), True, 'Сверены вымышленные условия blue-scenario')
        except (ValidationError, SourceDenied) as exc:
            raise CommandError(' '.join(exc.messages)) from exc
        self.stdout.write(f'Подтверждена учебная ставка {percent}%. Дождитесь монитора или выполните blue_scenario check.')
