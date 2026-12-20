"""Локальный центр событий. Единственный канал — кабинет владельца."""
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .models import Contract, Notice, Product, Profile, Watch
from .services import current_version, evaluate, remind


@transaction.atomic
def check_profile(profile_id):
    profile = Profile.objects.select_for_update().filter(pk=profile_id).first()
    if not profile:
        return 0
    now = timezone.now()
    today = timezone.localdate(now)
    count = 0
    contracts = Contract.objects.select_for_update().filter(
        owner_id=profile.owner_id, active=True, opened__lte=today
    ).order_by("pk")
    for contract in contracts:
        if contract.maturity and contract.maturity <= today:
            continue
        if profile.reminders and contract.kind == "fixed" and remind(contract.pk, today):
            _, created = Notice.objects.get_or_create(
                key=f"due:{contract.pk}:{contract.maturity}",
                defaults=dict(contract=contract, kind="due", horizon=contract.maturity),
            )
            count += created
        if not profile.monitor:
            continue
        for product in Product.objects.order_by("pk"):
            try:
                version = current_version(product, now)
            except ValidationError:
                continue
            watch, first = Watch.objects.select_related("version").get_or_create(
                contract=contract, product=product, defaults={"version": version},
            )
            old = watch.version
            if not first and version.pk != old.pk:
                watch.version = version
                watch.save(update_fields=["version"])
                if old.rate_bp != version.rate_bp:
                    _, created = Notice.objects.get_or_create(
                        key=f"rate:{contract.pk}:{version.pk}",
                        defaults=dict(contract=contract, kind="rate", version=version,
                                      previous_bp=old.rate_bp, horizon=today),
                    )
                    count += created
            try:
                result = evaluate(contract, version, profile, today).result
            except ValidationError:
                continue
            if result.delta_kop > 0 and result.delta_kop >= profile.threshold_rub * 100:
                _, created = Notice.objects.get_or_create(
                    key=f"gain:{contract.pk}:{version.pk}",
                    defaults=dict(contract=contract, kind="gain", version=version,
                                  delta_kop=result.delta_kop, horizon=result.horizon),
                )
                count += created
    return count


def scan():
    return sum(check_profile(pk) for pk in Profile.objects.exclude(
        monitor=False, reminders=False
    ).order_by("pk").values_list("pk", flat=True))
