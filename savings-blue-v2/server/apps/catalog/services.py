from datetime import date, timedelta
from hashlib import sha256

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from domain.finance.fixed import FixedOffer, SignedDeposit
from domain.finance.scenario import scenario

from .adapters import ADAPTERS, AI01, Candidate, LocalFixed
from .models import Contract, Decision, MaturityEvent, Observation, Product, Profile, Source, Version
from .permissions import DOCUMENT, MANUAL, STORAGE, Op, SourceDenied, require


def observation_rights(observation, now, *actions):
    operations = [*STORAGE, *actions]
    if observation.evidence.get("reply"):
        operations.append(Op.RESULT)
    require(observation.source, now, operations, observation.observed_at)


def validate(observation, now, *, publishing=False):
    operation = Op.PUBLISH if publishing else Op.COMPARE
    observation_rights(observation, now, Op.LOCAL, Op.DISPLAY, operation)
    _validate_contents(observation, now)


def _validate_contents(observation, now):
    adapter = ADAPTERS.get(observation.terms.get("adapter"))
    if adapter is None:
        raise ValidationError("Неизвестная версия адаптера.")
    parsed = Candidate(observation.terms, observation.evidence)
    adapter.validate(parsed, observation.raw)
    if (sha256(observation.raw.encode()).hexdigest() != observation.digest
            or parsed.terms["product"] != str(observation.product)):
        raise ValidationError("Поля или подтверждения не совпадают с документом.")
    if not timedelta(0) <= now - observation.observed_at < timedelta(hours=36):
        raise ValidationError("Требуется свежая проверка источника.")
    if parsed.evidence.get("issues"):
        raise ValidationError(parsed.evidence["issues"])
    terms = parsed.terms
    if terms["rules"] != "RUB_FIXED_ACT365_END" or terms["note"] != "Без бонусов и комиссий":
        raise ValidationError("Не поддерживается правило или сноска о бонусах и комиссиях.")
    if date.fromisoformat(terms["until"]) <= timezone.localdate(now):
        raise ValidationError("Срок предложения истёк.")


@transaction.atomic
def observe(product, source, raw, adapter_id=LocalFixed.key):
    product = Product.objects.select_for_update().get(pk=product.pk)
    source = Source.objects.select_for_update().get(pk=source.pk)
    now = timezone.now()
    operations = DOCUMENT if adapter_id == AI01.key else MANUAL
    require(source, now, operations)
    adapter = ADAPTERS[adapter_id]
    raw = adapter.fetch(adapter.discover(raw))
    if adapter_id == AI01.key:
        from .ai01.documents import decode
        if decode(raw).get("reply") is not None:
            operations = (*operations, Op.IMPORT_RESULT, Op.RESULT)
            require(source, now, operations)
    parsed = adapter.normalize(raw)
    adapter.validate(parsed, raw)
    if parsed.terms["product"] != str(product):
        raise ValidationError("Документ относится к другому продукту.")
    digest = sha256(raw.encode()).hexdigest()
    last = product.observation_set.only(
        "source_id", "digest", "terms", "observed_at",
    ).order_by("-pk").first()
    if adapter_id == AI01.key:
        # Не позволяем снять конфликт, убрав ранее представленный ответ из загрузки.
        prior = product.observation_set.filter(
            source=source, terms__adapter=AI01.key,
            evidence__document_sha256=parsed.evidence["document_sha256"],
        ).exclude(evidence__reply=None).only("observed_at").order_by("-pk").first()
        if prior:
            require(source, now, (*STORAGE, Op.RESULT, Op.EDITOR), prior.observed_at)
        if prior and prior.evidence["reply"] != parsed.evidence["reply"]:
            raise ValidationError("Для этих строк уже сохранён другой результат. "
                                  "Проверьте его или загрузите исправленный документ.")
    if (last and last.source_id == source.pk and last.digest == digest
            and last.terms["adapter"] == adapter_id
            and now - last.observed_at < timedelta(hours=36)):
        try:
            require(source, timezone.now(), operations, last.observed_at)
        except SourceDenied:
            pass  # Свежая загрузка не должна открывать старую редакцию.
        else:
            return last
    require(source, timezone.now(), operations, now)
    return Observation.objects.create(product=product, source=source, raw=raw,
                                      observed_at=now, digest=digest,
                                      terms=parsed.terms, evidence=parsed.evidence)


@transaction.atomic
def review(editor, observation, accepted, reason):
    if not editor.has_perm("catalog.review_tariff"):
        raise PermissionDenied
    if type(accepted) is not bool or not reason.strip():
        raise ValidationError("Требуется решение и обоснование.")
    product = Product.objects.select_for_update().get(pk=observation.product_id)
    current = product.observation_set.order_by("-pk").first()
    if current != observation or current.digest != observation.digest:
        raise ValidationError("Появилась новая редакция. Обновите страницу.")
    if hasattr(current, "decision"):
        raise ValidationError("Решение уже принято.")
    current.source = Source.objects.select_for_update().get(pk=current.source_id)
    observation_rights(current, timezone.now(), Op.EDITOR)
    if accepted:
        validate(current, timezone.now(), publishing=True)
    decision = Decision.objects.create(observation=current, editor=editor,
                                       accepted=accepted, reason=reason, decided_at=timezone.now())
    if accepted:
        terms = current.terms
        Version.objects.create(decision=decision, effective=terms["effective"],
                               until=terms["until"], days=terms["days"], rate_bp=terms["rate_bp"])
    return decision


def current_version(product, now):
    today = timezone.localdate(now)
    # Будущая редакция не должна скрыть спорную текущую или попасть в расчёт раньше срока.
    doc = product.observation_set.filter(
        terms__effective__lte=today.isoformat()
    ).select_related("source", "decision__version").order_by("-pk").first()
    if not doc:
        raise ValidationError("Нет действующего подтверждённого тарифа.")
    validate(doc, now)
    return _confirmed(doc)


def _confirmed(doc):
    if (not hasattr(doc, "decision") or not doc.decision.accepted
            or not hasattr(doc.decision, "version")):
        raise ValidationError("Последняя редакция не подтверждена.")
    version = doc.decision.version
    if (version.rate_bp, version.days, version.effective, version.until) != (
        doc.terms["rate_bp"], doc.terms["days"], date.fromisoformat(doc.terms["effective"]),
        date.fromisoformat(doc.terms["until"])
    ):
        raise ValidationError("Версия расходится с подтверждённым документом.")
    return version


def evaluate(contract, version, profile, today):
    if not contract.active or contract.opened > today:
        raise ValidationError("Договор не действует.")
    if profile and profile.liquid:
        raise ValidationError("Выбран свободный доступ к деньгам. Срочный вклад не подходит.")
    target = profile.target if profile else None
    if target and target <= today:
        raise ValidationError("Обновите дату цели в профиле.")
    signed = None
    if contract.kind == "fixed":
        if contract.opened == today:
            raise ValidationError("Вклад открыт сегодня. Переразмещение можно сравнить со следующего дня.")
        if not contract.maturity:
            raise ValidationError("Неизвестен срок вклада.")
        if target and target < contract.maturity:
            raise ValidationError("Цель наступает до погашения действующего вклада.")
        horizon = contract.maturity
        signed = SignedDeposit(contract.opened, horizon, contract.principal_kop,
                               contract.rate_bp, contract.early_rate_bp)
    elif contract.kind == "daily" and target:
        horizon = target
    else:
        raise ValidationError("Укажите дату цели для счёта в профиле.")
    offer = FixedOffer(today + timedelta(days=version.days), version.rate_bp)
    try:
        return scenario(contract.principal_kop, contract.rate_bp, signed, offer, today, horizon)
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc


def calculate(contract, product):
    now = timezone.now()
    version = current_version(product, now)
    profile = Profile.objects.filter(owner_id=contract.owner_id).first()
    return version, evaluate(contract, version, profile, timezone.localdate(now)).result


@transaction.atomic
def remind(contract_id, today):
    contract = Contract.objects.select_for_update().get(pk=contract_id)
    if not contract.active or not contract.maturity or not 1 <= (contract.maturity - today).days <= 14:
        return False
    return MaturityEvent.objects.get_or_create(contract=contract, maturity=contract.maturity)[1]
