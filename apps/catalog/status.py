"""Состояние проверок владельца. Чтение страницы не меняет результат монитора."""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db.models import OuterRef, Q, Subquery
from django.utils import timezone

from .models import Contract, Observation, PairCheck, Product
from .permissions import HISTORY, STORAGE, Op, permitted_ids
from .services import _confirmed, _validate_contents


def _available(now):
    """Сначала последняя редакция, затем права. Запрет не открывает старую."""
    latest = (Observation.objects.filter(
        product_id=OuterRef("product_id"),
        terms__effective__lte=timezone.localdate(now).isoformat(),
    ).order_by("-pk").values("pk")[:1])
    scope = (*STORAGE, *HISTORY, Op.LOCAL, Op.COMPARE)
    needs_result = Q(evidence__has_key="reply") & ~Q(evidence__reply=None)
    docs = (Observation.objects.filter(
        Q(source_id__in=permitted_ids(now, scope, OuterRef("observed_at"))),
        ~needs_result | Q(source_id__in=permitted_ids(now, [Op.RESULT], OuterRef("observed_at"))),
        pk=Subquery(latest),
    ).select_related("product", "decision__version"))
    available = {}
    for doc in docs:
        try:
            _validate_contents(doc, now)
            available[doc.product_id] = _confirmed(doc)
        except ValidationError:
            available[doc.product_id] = None
    return available


def monitoring_status(owner, profile):
    now = timezone.now()
    today = timezone.localdate(now)
    contracts = list(Contract.objects.filter(owner=owner, active=True, opened__lte=today)
                     .filter(Q(maturity__isnull=True) | Q(maturity__gt=today)).order_by("pk"))
    checks = {(item.contract_id, item.product_id): item
              for item in PairCheck.objects.filter(contract__in=contracts)}
    enabled = profile and profile.monitor
    interval = getattr(settings, "MONITOR_INTERVAL_SECONDS", 0)
    rows = []
    terms = [c for c in contracts if c.kind == "fixed"]
    if not contracts or not enabled and not checks:
        return {"contracts": contracts, "terms": terms, "rows": rows}
    available = _available(now)
    for product in Product.objects.order_by("pk"):
        version = available.get(product.pk)
        issue = None
        if product.pk not in available:
            issue = PairCheck.Outcome.SOURCE
        elif version is None:
            issue = PairCheck.Outcome.STALE
        for contract in contracts:
            check = checks.get((contract.pk, product.pk))
            ok = False
            if issue:
                text = issue.label
            elif not enabled:
                text = "На паузе"
            elif not check:
                text = "Ещё не проверяли"
            elif (profile.settings_changed_at and profile.settings_changed_at > check.attempted_at
                  or version.decision.decided_at > check.attempted_at):
                text = "Ожидается новая проверка"
            elif interval and (now - check.attempted_at).total_seconds() > 2 * interval:
                text = "Нет свежей проверки"
            else:
                text = check.get_outcome_display()
                ok = check.outcome in (PairCheck.Outcome.EVENT, PairCheck.Outcome.BELOW,
                                       PairCheck.Outcome.QUIET)
            rows.append(dict(contract=contract, product=product if not issue else None,
                             check=check, text=text,
                             ok=ok))
    complete = bool(rows) and all(row["ok"] for row in rows)
    return {
        "contracts": contracts, "terms": terms, "rows": rows,
        "last": max(row["check"].succeeded_at for row in rows) if complete else None,
        "partial": enabled and not complete and any(row["ok"] for row in rows),
    }
