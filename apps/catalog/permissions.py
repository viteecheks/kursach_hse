"""Реестр источников. Новый допуск не наследуется из старых флагов."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Count, Exists, OuterRef, Q
from django.utils import timezone

from .models import Operation as Op, Source, SourcePermission

STORAGE = (Op.RAW, Op.EVIDENCE, Op.ARCHIVE)
MANUAL = (*STORAGE, Op.MANUAL, Op.LOCAL, Op.EDITOR)
DOCUMENT = (*STORAGE, Op.UPLOAD, Op.LOCAL, Op.EDITOR)
HISTORY = (Op.HISTORY, Op.DISPLAY)
DEMO = (*MANUAL, Op.UPLOAD, Op.IMPORT_RESULT, Op.RESULT, Op.PUBLISH,
        Op.COMPARE, Op.DISPLAY, Op.HISTORY)


class SourceDenied(ValidationError):
    """Не раскрывать содержимое закрытого источника в ошибке."""


def grants(now):
    # Фильтр срока окончания применяется после выбора последнего решения.
    started = SourcePermission.objects.filter(starts_at__lte=now, recorded_at__lte=now)
    later = started.filter(source_id=OuterRef("source_id"), operation=OuterRef("operation"),
                           pk__gt=OuterRef("pk"))
    return started.filter(~Exists(later), granted=True, ends_at__gt=now)


def permitted_ids(now, operations, observed_at=None):
    ops = set(operations)
    if not ops or not ops.issubset(Op.values):
        raise ValueError("Нужен непустой набор известных операций")
    allowed = grants(now).filter(operation__in=ops)
    if observed_at is not None:
        allowed = allowed.filter(Q(include_prior=True) | Q(
            starts_at__lte=observed_at, recorded_at__lte=observed_at,
        ))
    return (allowed.order_by().values("source_id").annotate(n=Count("pk"))
            .filter(n=len(ops)).values("source_id"))


def require(source, now, operations, observed_at=None):
    if not permitted_ids(now, operations, observed_at).filter(source_id=source.pk).exists():
        raise SourceDenied("Источник не разрешён для этого действия или срок разрешения истёк.")


@transaction.atomic
def register(actor, entry):
    if not actor.is_staff or not actor.has_perm("catalog.add_sourcepermission"):
        raise PermissionDenied
    if entry.pk:
        raise ValidationError("Создайте новое решение.")
    Source.objects.select_for_update().get(pk=entry.source_id)
    entry.actor = actor
    entry.recorded_at = timezone.now()
    entry.full_clean()
    entry.save(force_insert=True)
    return entry


def grant_demo(source, until):
    """Только для новой вымышленной фикстуры команды demo и тестов."""
    now = timezone.now()
    SourcePermission.objects.bulk_create([
        SourcePermission(source=source, operation=op, granted=True, basis="Собственный учебный пример",
                         starts_at=now, recorded_at=now, ends_at=until)
        for op in DEMO
    ])
