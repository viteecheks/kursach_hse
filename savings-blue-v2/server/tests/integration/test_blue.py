import json
from datetime import timedelta
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from apps.catalog.models import Article, Contract, Goal, PairCheck, Product, Profile, Source
from apps.catalog.monitor import scan
from apps.catalog.permissions import grant_demo
from apps.catalog.services import observe, review


class BlueDashboardTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.owner = User.objects.create_user('owner')
        self.other = User.objects.create_user('other')
        self.editor = User.objects.create_superuser('editor')
        self.client.force_login(self.owner)
        self.today = timezone.localdate()
        self.target = self.today + timedelta(days=90)

    def post_json(self, url, data):
        return self.client.post(url, json.dumps(data), content_type='application/json')

    def publish(self, source, product, rate):
        raw = (f'product={product}\neffective={self.today}\nuntil={self.today+timedelta(days=30)}\n'
               f'days=90\nrate_bp={rate}\nrules=RUB_FIXED_ACT365_END\nnote=Без бонусов и комиссий')
        review(self.editor, observe(product, source, raw), True, 'Учебные условия сверены')

    def test_finance_and_monitor_are_used_by_new_dashboard(self):
        source = Source.objects.create(name='Синтетика')
        grant_demo(source, timezone.now() + timedelta(days=10))
        offer = Product.objects.create(bank='Г', name='90 дней')
        fixed = Contract.objects.create(owner=self.owner, kind='fixed', opened=self.today-timedelta(days=90),
                                        maturity=self.target, principal_kop=10000000,
                                        rate_bp=1600, early_rate_bp=0)
        daily = Contract.objects.create(owner=self.owner, kind='daily', opened=self.today-timedelta(days=90),
                                        principal_kop=10000000, rate_bp=1100)
        Profile.objects.create(owner=self.owner, target=self.target, threshold_rub=1600, monitor=True)
        self.publish(source, offer, 1700)
        self.assertEqual(scan(), 0)
        self.publish(source, offer, 1800)
        self.assertEqual(scan(), 3)
        self.assertEqual(scan(), 0)
        fixed_result = self.client.get(f'/app/api/compare/{fixed.pk}/{offer.pk}/').json()
        daily_result = self.client.get(f'/app/api/compare/{daily.pk}/{offer.pk}/').json()
        self.assertEqual(fixed_result['delta'], -3452.05)
        self.assertEqual(fixed_result['lost'], 3945.21)
        self.assertEqual(daily_result['delta'], 1726.03)
        self.assertEqual(len(self.client.get('/app/api/state/').json()['events']), 3)
        PairCheck.objects.update_or_create(contract=fixed, product=offer,
            defaults={'attempted_at': timezone.now(), 'outcome': PairCheck.Outcome.ERROR})
        self.assertEqual(self.client.get(f'/app/api/compare/{fixed.pk}/{offer.pk}/').status_code, 422)
        self.assertEqual(scan(), 0)
        self.assertEqual(self.client.get(f'/app/api/compare/{fixed.pk}/{offer.pk}/').status_code, 200)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get('/app/api/state/').json()['events'], [])
        self.assertEqual(self.client.get(f'/app/api/compare/{fixed.pk}/{offer.pk}/').status_code, 404)

    def test_goal_completion_and_undo_restore_exact_value(self):
        goal = Goal.objects.create(owner=self.owner, name='Ноутбук', description='Работа',
                                   target_kop=15000000, saved_kop=6734210)
        self.assertEqual(self.post_json(f'/app/api/goals/{goal.pk}/', {'action': 'complete'}).status_code, 200)
        goal.refresh_from_db()
        self.assertEqual(goal.saved_kop, goal.target_kop)
        self.assertTrue(goal.before_completion)
        self.assertEqual(self.post_json(f'/app/api/goals/{goal.pk}/', {'action': 'undo'}).status_code, 200)
        goal.refresh_from_db()
        self.assertEqual(goal.saved_kop, 6734210)
        self.assertIsNone(goal.before_completion)
        self.client.force_login(self.other)
        self.assertEqual(self.post_json(f'/app/api/goals/{goal.pk}/', {'action': 'delete'}).status_code, 404)

    def test_article_is_editorial_and_read_per_user(self):
        article = Article.objects.create(title='Правила оформления', summary='Что проверить',
                                         body='Учебный текст', published=True)
        self.assertEqual(self.client.get('/app/api/state/').json()['events'][0]['type'], 'news')
        self.assertEqual(self.post_json(f'/app/api/articles/{article.pk}/read/', {}).status_code, 200)
        self.assertTrue(self.client.get('/app/api/state/').json()['events'][0]['read'])
        self.client.force_login(self.other)
        self.assertFalse(self.client.get('/app/api/state/').json()['events'][0]['read'])
        self.assertEqual(self.client.get(f'/app/articles/{article.pk}/').status_code, 200)

    def test_saving_double_submit_creates_one_contract_and_edit_archives_old_terms(self):
        token = str(uuid4())
        fields = dict(token=token, kind='fixed', name='Мой вклад', bank='Банк А',
                      amount='100000', rate='16', early='0',
                      opened=(self.today-timedelta(days=90)).isoformat(),
                      maturity=self.target.isoformat())
        first = self.post_json('/app/api/savings/', fields)
        second = self.post_json('/app/api/savings/', fields)
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.json()['saving']['id'], second.json()['saving']['id'])
        self.assertEqual(Contract.objects.filter(owner=self.owner, active=True).count(), 1)
        prior = first.json()['saving']['id']
        revised = self.post_json(f'/app/api/savings/{prior}/', {**fields, 'token':str(uuid4()), 'rate':'17'})
        self.assertEqual(revised.status_code, 200)
        self.assertNotEqual(revised.json()['saving']['id'], prior)
        self.assertFalse(Contract.objects.get(pk=prior).active)
        self.assertEqual(Contract.objects.get(pk=prior).rate_bp, 1600)
