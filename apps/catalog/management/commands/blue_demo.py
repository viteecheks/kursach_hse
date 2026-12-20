"""Seed a local synthetic account and run the verified monitor scenario."""
import secrets
from datetime import timedelta
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.core.exceptions import ValidationError
from django.utils import timezone

from apps.catalog.models import Article, Contract, Goal, Product, Profile, SavingLabel, Source
from apps.catalog.monitor import scan
from apps.catalog.permissions import grant_demo
from apps.catalog.services import observe, review
from apps.catalog.services import SourceDenied, current_version


class Command(BaseCommand):
    help = 'Create a synthetic account, approved offer, and monitor events for the blue dashboard.'

    def handle(self, *args, **options):
        today = timezone.localdate()
        end = today + timedelta(days=90)
        users = get_user_model()
        owner, created = users.objects.get_or_create(username='blue_demo')
        password = secrets.token_urlsafe(15)
        owner.set_password(password)
        owner.save(update_fields=['password'])
        editor, _ = users.objects.get_or_create(username='blue_editor', defaults={'is_staff': True, 'is_superuser': True})
        if not editor.is_superuser:
            editor.is_superuser = True
            editor.save(update_fields=['is_superuser'])
        source, _ = Source.objects.get_or_create(name='Учебный каталог blue-demo')
        grant_demo(source, timezone.now() + timedelta(days=30))
        offer, _ = Product.objects.get_or_create(bank='Г', name='Вклад на 90 дней')
        profile, _ = Profile.objects.get_or_create(owner=owner)
        profile.target, profile.threshold_rub = end, 1600
        profile.monitor, profile.reminders, profile.liquid = True, True, False
        profile.save()
        if created or not Contract.objects.filter(owner=owner, active=True).exists():
            fixed = Contract.objects.create(owner=owner, submission=uuid4(), kind='fixed',
                opened=today-timedelta(days=90), maturity=end, principal_kop=10000000,
                rate_bp=1600, early_rate_bp=0)
            SavingLabel.objects.create(contract=fixed, name='Вклад «Стабильный»', bank='Банк А')
            daily = Contract.objects.create(owner=owner, submission=uuid4(), kind='daily',
                opened=today-timedelta(days=90), maturity=None, principal_kop=10000000,
                rate_bp=1100, early_rate_bp=None)
            SavingLabel.objects.create(contract=daily, name='Накопительный счёт', bank='Банк Д')
        if not Goal.objects.filter(owner=owner).exists():
            Goal.objects.create(owner=owner, name='Новый ноутбук', description='Замена рабочего устройства',
                                target_kop=15000000, saved_kop=2500000)
        Article.objects.get_or_create(title='Новые требования к оформлению вклада: что проверить',
            defaults={'summary':'Разбираем документы, условия и вопросы, которые стоит уточнить перед оформлением.',
                      'body':'Перед открытием вклада проверьте полные условия тарифа, порядок выплаты процентов и правила досрочного закрытия. Сверьте сведения в договоре с опубликованными условиями банка. Этот учебный материал не связан с вашими договорами.',
                      'published':True})
        try:
            current_version(offer, timezone.now())
        except (ValidationError, SourceDenied):
            if not offer.observation_set.exists():
                self.publish(editor, source, offer, 1700, today)
                scan()
            self.publish(editor, source, offer, 1800, today)
        scan()
        scan()
        self.stdout.write(self.style.SUCCESS('Учебный кабинет: http://127.0.0.1:8000/app/'))
        self.stdout.write(f'Логин: {owner.username}\nПароль для этого запуска: {password}')
        self.stdout.write('Данные вымышлены. Не используйте этот аккаунт для реальных сведений.')

    def publish(self, editor, source, product, rate, today):
        raw = (f'product={product}\neffective={today}\nuntil={today+timedelta(days=30)}\n'
               f'days=90\nrate_bp={rate}\nrules=RUB_FIXED_ACT365_END\nnote=Без бонусов и комиссий')
        observation = observe(product, source, raw)
        review(editor, observation, True, 'Сверены вымышленные условия blue-demo')
