"""Server-backed blue dashboard over the verified MVP finance and monitor services."""
import json
from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

from django.contrib.auth.decorators import login_required
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST
from django.views.decorators.csrf import ensure_csrf_cookie

from .access import visible_notices
from .forms import SavingForm
from .models import Article, ArticleRead, Contract, EventPreference, Goal, PairCheck, Product, Profile, SavingLabel
from .services import SourceDenied, current_version, evaluate


def fail(message, status=400):
    return JsonResponse({'error': message}, status=status)


def body(request):
    try:
        value = json.loads(request.body)
    except (ValueError, UnicodeDecodeError):
        raise ValueError('Некорректные данные запроса.')
    if not isinstance(value, dict):
        raise ValueError('Ожидается объект с полями.')
    return value


def amount(value, *, positive=False):
    try:
        rub = Decimal(str(value))
    except (ValueError, TypeError, ArithmeticError):
        raise ValueError('Укажите сумму числом.')
    if not rub.is_finite() or rub < (Decimal('0.01') if positive else 0) or rub > 1000000000:
        raise ValueError('Сумма вне допустимого диапазона.')
    kop = rub * 100
    if kop != kop.to_integral_value():
        raise ValueError('Сумма должна быть с точностью до копейки.')
    return int(kop)


def goal_fields(data):
    name = str(data.get('name', '')).strip()
    description = str(data.get('description', '')).strip()
    if not name or len(name) > 60 or not description or len(description) > 240:
        raise ValueError('Проверьте название и описание цели.')
    target = amount(data.get('targetAmount'), positive=True)
    saved = amount(data.get('savedAmount', 0))
    raw_date = data.get('deadline') or None
    if raw_date:
        try:
            deadline = date.fromisoformat(raw_date)
        except (ValueError, TypeError):
            raise ValueError('Укажите срок в формате ГГГГ-ММ-ДД.')
    else:
        deadline = None
    return dict(name=name, description=description, target_kop=target,
                saved_kop=saved, deadline=deadline)


def goal_json(goal):
    return dict(id=goal.pk, name=goal.name, description=goal.description,
                targetAmount=goal.target_kop / 100, savedAmount=goal.saved_kop / 100,
                deadline=goal.deadline.isoformat() if goal.deadline else '',
                completed=goal.saved_kop >= goal.target_kop,
                canUndo=bool(goal.before_completion))


def saving_json(contract):
    label = getattr(contract, 'label', None)
    return dict(id=contract.pk, kind=contract.kind,
                name=label.name if label else f'{contract.get_kind_display()} № {contract.pk}',
                bank=label.bank if label else 'Мой банк',
                amount=contract.principal_kop / 100, rate=contract.rate_bp / 100,
                early=None if contract.early_rate_bp is None else contract.early_rate_bp / 100,
                opened=contract.opened.isoformat(),
                maturity=contract.maturity.isoformat() if contract.maturity else '')


def notice_json(notice):
    text = {'gain': 'Новые условия могут увеличить доход к выбранной дате.',
            'rate': 'Ставка подтверждённого предложения изменилась.',
            'due': 'Срок вашего вклада скоро закончится.'}[notice.kind]
    return dict(id=f'notice-{notice.pk}', type=notice.kind,
                title=notice.get_kind_display(), text=text, read=notice.read,
                time=timezone.localtime(notice.created_at).strftime('%d.%m.%Y %H:%M'),
                contractId=notice.contract_id, articleId=None)


@login_required
@require_GET
@ensure_csrf_cookie
def dashboard(request):
    return render(request, 'catalog/blue.html')


@login_required
@require_GET
def state(request):
    profile = Profile.objects.filter(owner=request.user).first()
    pref = EventPreference.objects.filter(owner=request.user).first()
    contracts = Contract.objects.filter(owner=request.user, active=True).select_related('label').order_by('-pk')
    allowed = {k for k in ('gain', 'rate', 'due') if pref is None or getattr(pref, k)}
    notices = [notice_json(n) for n in visible_notices(request.user, timezone.now())
               .select_related('contract').order_by('-pk') if n.kind in allowed]
    if pref is None or pref.news:
        read_articles = set(ArticleRead.objects.filter(owner=request.user).values_list('article_id', flat=True))
        notices += [dict(id=f'article-{a.pk}', type='news', title=a.title, text=a.summary,
                         read=a.pk in read_articles, time=timezone.localtime(a.published_at).strftime('%d.%m.%Y %H:%M'),
                         articleId=a.pk, contractId=None)
                    for a in Article.objects.filter(published=True)]
    offers = []
    products = list(Product.objects.order_by('pk'))
    availability = {}
    for product in products:
        try:
            version = current_version(product, timezone.now())
        except SourceDenied:
            availability[product.pk] = (None, 'Предложение недоступно')
            continue
        except ValidationError:
            availability[product.pk] = (None, 'Нет свежей подтверждённой версии')
            continue
        availability[product.pk] = (version, None)
        offers.append(dict(id=product.pk, name=product.name, bank=product.bank,
                           rate=version.rate_bp / 100, days=version.days,
                           until=version.until.isoformat()))
    checks = {(check.contract_id, check.product_id): check for check in
              PairCheck.objects.filter(contract__owner=request.user, contract__active=True)}
    statuses = []
    for contract in contracts:
        for product in products:
            version, issue = availability[product.pk]
            check = checks.get((contract.pk, product.pk))
            if issue:
                outcome = issue
            elif profile and not profile.monitor:
                outcome = 'На паузе'
            elif not check:
                outcome = 'Ещё не проверяли'
            elif (profile and profile.settings_changed_at and profile.settings_changed_at > check.attempted_at
                  or version.decision.decided_at > check.attempted_at):
                outcome = 'Ожидается новая проверка'
            elif settings.MONITOR_INTERVAL_SECONDS and (timezone.now() - check.attempted_at).total_seconds() > 2 * settings.MONITOR_INTERVAL_SECONDS:
                outcome = 'Нет свежей проверки'
            else:
                outcome = check.get_outcome_display()
            statuses.append({'contractId': contract.pk, 'productId': product.pk,
                             'outcome': outcome,
                             'attempted': timezone.localtime(check.attempted_at).strftime('%d.%m.%Y %H:%M') if check else None})
    return JsonResponse({
        'savings': [saving_json(c) for c in contracts],
        'goals': [goal_json(g) for g in Goal.objects.filter(owner=request.user)],
        'events': notices, 'offers': offers,
        'settings': {
            'goal': profile.goal if profile else 'growth',
            'target': profile.target.isoformat() if profile and profile.target else '',
            'threshold': profile.threshold_rub if profile else 0,
            'liquid': profile.liquid if profile else False,
            'monitor': profile.monitor if profile else False,
            'reminders': profile.reminders if profile else False,
            'delivery': pref.delivery if pref else 'each',
            'types': {k: getattr(pref, k) if pref else True for k in ('gain', 'rate', 'due', 'news')},
        },
        'checks': statuses,
    })


@login_required
@require_POST
def goal_action(request, pk=None):
    try:
        data = body(request)
        action = data.get('action', 'save')
        if action == 'save':
            fields = goal_fields(data)
            if pk:
                goal = get_object_or_404(Goal, pk=pk, owner=request.user)
                for key, value in fields.items():
                    setattr(goal, key, value)
                # A manual edit supersedes any previous completion snapshot.
                goal.before_completion = None
                goal.save()
            else:
                goal = Goal.objects.create(owner=request.user, **fields)
            return JsonResponse({'goal': goal_json(goal)})
        goal = get_object_or_404(Goal, pk=pk, owner=request.user)
        if action == 'delete':
            goal.delete()
            return JsonResponse({'ok': True})
        if action == 'complete':
            if goal.saved_kop < goal.target_kop:
                goal.before_completion = {'name': goal.name, 'description': goal.description,
                                          'target_kop': goal.target_kop, 'saved_kop': goal.saved_kop,
                                          'deadline': goal.deadline.isoformat() if goal.deadline else None}
                goal.saved_kop = goal.target_kop
                goal.save(update_fields=['before_completion', 'saved_kop'])
            return JsonResponse({'goal': goal_json(goal)})
        if action == 'undo':
            if not goal.before_completion:
                return fail('Предыдущее состояние цели не сохранено.', 409)
            previous = goal.before_completion
            for key in ('name', 'description', 'target_kop', 'saved_kop'):
                setattr(goal, key, previous[key])
            goal.deadline = date.fromisoformat(previous['deadline']) if previous['deadline'] else None
            goal.before_completion = None
            goal.save()
            return JsonResponse({'goal': goal_json(goal)})
        return fail('Неизвестное действие.')
    except ValueError as exc:
        return fail(str(exc))


@login_required
@require_POST
@transaction.atomic
def saving_action(request, pk=None):
    try:
        data = body(request)
        action = data.get('action', 'save')
        token = None
        if action == 'save' and data.get('token'):
            try:
                token = UUID(str(data['token']))
            except (ValueError, TypeError):
                return fail('Некорректный идентификатор сохранения.')
            prior = Contract.objects.filter(submission=token).select_related('label').first()
            if prior:
                if prior.owner_id != request.user.pk:
                    return fail('Запись уже принадлежит другому пользователю.', 409)
                return JsonResponse({'saving': saving_json(prior)})
        current = get_object_or_404(Contract, pk=pk, owner=request.user, active=True) if pk else None
        if action == 'delete':
            if not current:
                return fail('Сбережение не найдено.', 404)
            current.active = False
            current.save(update_fields=['active'])
            return JsonResponse({'ok': True})
        if action != 'save':
            return fail('Неизвестное действие.')
        name, bank = str(data.get('name', '')).strip(), str(data.get('bank', '')).strip()
        if not name or len(name) > 60 or not bank or len(bank) > 60:
            return fail('Проверьте название и банк.')
        form = SavingForm({key: data.get(key, '') for key in ('kind', 'amount', 'rate', 'opened', 'maturity', 'early')})
        if not form.is_valid():
            return JsonResponse({'error': 'Проверьте условия сбережения.', 'fields': form.errors.get_json_data()}, status=400)
        # Financial terms are immutable once monitored. An edit starts a new contract;
        # old notices retain their original contract and provenance.
        contract = form.create(request.user, token or uuid4())
        SavingLabel.objects.get_or_create(contract=contract, defaults={'name': name, 'bank': bank})
        if current:
            current.active = False
            current.save(update_fields=['active'])
        return JsonResponse({'saving': saving_json(contract)})
    except ValueError as exc:
        return fail(str(exc))


@login_required
@require_POST
def settings_action(request):
    try:
        data = body(request)
        target_raw = data.get('target') or None
        target = date.fromisoformat(target_raw) if target_raw else None
        if target and target <= timezone.localdate():
            raise ValueError('Дата цели должна быть в будущем.')
        threshold = int(data.get('threshold', 0))
        if threshold < 0 or threshold > 1000000000:
            raise ValueError('Проверьте порог выгоды.')
        goal = data.get('goal', 'growth')
        if goal not in ('growth', 'reserve', 'purchase'):
            raise ValueError('Неизвестный вид цели.')
        delivery = data.get('delivery', 'each')
        if delivery not in ('each', 'digest'):
            raise ValueError('Неизвестная частота событий.')
        types = data.get('types', {})
        if not isinstance(types, dict):
            raise ValueError('Проверьте типы событий.')
        profile, _ = Profile.objects.get_or_create(owner=request.user)
        profile.goal, profile.target, profile.threshold_rub = goal, target, threshold
        profile.liquid = data.get('liquid') is True
        profile.monitor = data.get('monitor') is True
        profile.reminders = data.get('reminders') is True
        profile.settings_changed_at = timezone.now()
        profile.save()
        pref, _ = EventPreference.objects.get_or_create(owner=request.user)
        pref.delivery = delivery
        for key in ('gain', 'rate', 'due', 'news'):
            setattr(pref, key, types.get(key) is True)
        pref.save()
        return JsonResponse({'ok': True})
    except (ValueError, TypeError) as exc:
        return fail(str(exc))


@login_required
@require_POST
def read_event(request, pk):
    updated = visible_notices(request.user, timezone.now()).filter(pk=pk).update(read=True)
    return JsonResponse({'ok': bool(updated)}, status=200 if updated else 404)


@login_required
@require_POST
def read_article(request, pk):
    article = get_object_or_404(Article, pk=pk, published=True)
    ArticleRead.objects.get_or_create(owner=request.user, article=article)
    return JsonResponse({'ok': True})


@login_required
@require_GET
def comparison(request, pk, product_id):
    contract = get_object_or_404(Contract, pk=pk, owner=request.user, active=True)
    product = get_object_or_404(Product, pk=product_id)
    try:
        version = current_version(product, timezone.now())
        profile = Profile.objects.filter(owner=request.user).first()
        if profile and profile.monitor and PairCheck.objects.filter(
                contract=contract, product=product, outcome=PairCheck.Outcome.ERROR,
                attempted_at__gte=version.decision.decided_at).exists():
            return fail('Последняя проверка не завершена. Дождитесь следующего прохода.', 422)
        case = evaluate(contract, version, profile, timezone.localdate())
    except (ValidationError, SourceDenied) as exc:
        return fail(' '.join(exc.messages) if isinstance(exc, ValidationError) else str(exc), 422)
    result = case.result
    return JsonResponse({'contract': saving_json(contract),
                         'offer': {'name': product.name, 'bank': product.bank, 'rate': version.rate_bp / 100,
                                   'days': version.days, 'until': version.until.isoformat()},
                         'horizon': result.horizon.isoformat(),
                         'keepIncome': result.keep_interest_kop / 100,
                         'switchIncome': result.switch_interest_kop / 100,
                         'delta': result.delta_kop / 100,
                         'lost': case.lost_kop / 100,
                         'earlyIncome': result.early_interest_kop / 100,
                         'newIncome': result.new_interest_kop / 100,
                         'idleDays': case.idle_days})


@login_required
@require_GET
def article(request, pk):
    item = get_object_or_404(Article, pk=pk, published=True)
    return render(request, 'catalog/blue_article.html', {'article': item})
