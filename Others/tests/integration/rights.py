from datetime import timedelta

from django.utils import timezone

from apps.catalog.models import SourcePermission
from apps.catalog.permissions import Op, register


def set_right(actor, source, op, grant=False, *, prior=False, until=None, start=None):
    return register(actor, SourcePermission(
        source=source, operation=op, granted=grant, basis="Учебная проверка",
        starts_at=start or timezone.now(), ends_at=(until or timezone.now() + timedelta(days=1))
        if grant else None, include_prior=prior,
    ))


def expire_now(source):
    now = timezone.now()
    for op in [Op.DISPLAY, Op.MANUAL]:
        SourcePermission.objects.create(source=source, operation=op, granted=True,
                                        basis="Срок истёк", starts_at=now - timedelta(days=1),
                                        ends_at=now, include_prior=True)
