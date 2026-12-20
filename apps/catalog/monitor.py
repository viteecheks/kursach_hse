"""Локальный центр событий. Единственный канал — кабинет владельца."""
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .access import historical_versions
from .models import Contract, Notice, Product, Profile, Source, Watch
from .services import current_version, evaluate, remind


def check_offer(contract, profile, product):
    """Вызывается под блокировками профиля, продукта и источников."""
    now = timezone.now()
    today = timezone.localdate(now)
    try:
        version = current_version(product, now)
    except ValidationError:
        return 0
    permitted = historical_versions(timezone.now()).filter(decision__observation__product=product)
    if not permitted.filter(pk=version.pk).exists():
        return 0
    watch, first = Watch.objects.get_or_create(
        contract=contract, product=product, defaults={"version": version},
    )
    count = 0
    if not first and version.pk != watch.version_id:
        # Не выбираем даже число из закрытой версии. Б становится новой опорой.
        old = permitted.filter(pk=watch.version_id).first()
        watch.version = version
        watch.save(update_fields=["version"])
        if old and old.rate_bp != version.rate_bp:
            _, created = Notice.objects.get_or_create(
                key=f"rate:{contract.pk}:{version.pk}",
                defaults=dict(contract=contract, kind="rate", version=version,
                              previous_version=old, previous_bp=old.rate_bp, horizon=today),
            )
            count += created
    try:
        result = evaluate(contract, version, profile, today).result
    except ValidationError:
        return count
    if result.delta_kop > 0 and result.delta_kop >= profile.threshold_rub * 100:
        _, created = Notice.objects.get_or_create(
            key=f"gain:{contract.pk}:{version.pk}",
            defaults=dict(contract=contract, kind="gain", version=version,
                          delta_kop=result.delta_kop, horizon=result.horizon),
        )
        count += created
    return count


@transaction.atomic
def check_profile(profile_id):
    profile = Profile.objects.select_for_update().filter(pk=profile_id).first()
    if not profile:
        return 0
    today = timezone.localdate()
    count = 0
    contracts = list(Contract.objects.select_for_update().filter(
        owner_id=profile.owner_id, active=True, opened__lte=today
    ).order_by("pk"))
    active = [c for c in contracts if not c.maturity or c.maturity > today]
    for contract in active:
        if profile.reminders and contract.kind == "fixed" and remind(contract.pk, today):
            _, created = Notice.objects.get_or_create(
                key=f"due:{contract.pk}:{contract.maturity}",
                defaults=dict(contract=contract, kind="due", horizon=contract.maturity),
            )
            count += created
    if not profile.monitor or not active:
        return count

    # Как в observe/review, сначала продукт, затем источник. Для учебного
    # каталога берём блокировки по pk один раз на профиль, до проверки прав.
    products = list(Product.objects.select_for_update().order_by("pk"))
    source_ids = Product.objects.filter(pk__in=[p.pk for p in products]).values("observation__source_id")
    list(Source.objects.select_for_update().filter(pk__in=source_ids).order_by("pk").values_list("pk", flat=True))
    for product in products:
        for contract in active:
            count += check_offer(contract, profile, product)
    return count


def scan():
    return sum(check_profile(pk) for pk in Profile.objects.exclude(
        monitor=False, reminders=False
    ).order_by("pk").values_list("pk", flat=True))
