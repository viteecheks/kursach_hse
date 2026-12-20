"""Права на архив вычисляются при каждом чтении, отдельно от нового импорта."""
from django.db.models import Exists, F, OuterRef, Q
from django.utils import timezone

from .models import Notice, Observation, Version
from .permissions import HISTORY, STORAGE, Op, permitted_ids


def editor_observations():
    now = timezone.now()
    newer = Observation.objects.filter(product_id=OuterRef("product_id"), pk__gt=OuterRef("pk"))
    def allowed(*ops):
        return Q(source_id__in=permitted_ids(now, ops, OuterRef("observed_at")))

    has_reply = Q(terms__adapter="ai01-v1") & ~Q(evidence__reply=None)
    return Observation.objects.filter(
        allowed(*STORAGE, Op.EDITOR),
        ~has_reply | allowed(Op.RESULT),
        (Q(decision__isnull=True) & ~Exists(newer)) | allowed(*HISTORY),
    )


def historical_versions(now):
    return Version.objects.filter(
        decision__accepted=True,
        decision__observation__source_id__in=permitted_ids(
            now, HISTORY, OuterRef("decision__observation__observed_at")
        ),
    )


def visible_notices(user, now):
    versions = historical_versions(now)
    rate = Q(
        kind="rate", previous_version__in=versions,
        previous_bp=F("previous_version__rate_bp"),
        previous_version__decision__observation__product_id=F("version__decision__observation__product_id"),
    )
    gain = Q(kind="gain", previous_version__isnull=True, previous_bp__isnull=True)
    due = Q(kind="due", version__isnull=True, previous_version__isnull=True,
            previous_bp__isnull=True, delta_kop__isnull=True)
    return Notice.objects.filter(contract__owner=user).filter(
        due | (Q(version__in=versions) & (rate | gain))
    )
