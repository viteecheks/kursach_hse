"""ADR-006, этап 1. Только агрегаты и технические идентификаторы области."""
from django.db import connection, transaction
from django.db.models import Q
from django.utils import timezone

from .models import (
    Contract, Decision, MaturityEvent, Notice, Observation, Operation, PairCheck, Product,
    Profile, Source, SourcePermission, Version, Watch,
)


def _permissions(source_id, docs, now):
    rows = SourcePermission.objects.filter(source_id=source_id, recorded_at__lte=now)
    latest = rows.filter(starts_at__lte=now).order_by("operation", "-pk").distinct(
        "operation"
    ).values("operation", "granted", "ends_at", "starts_at", "recorded_at", "include_prior")
    decisions = {row["operation"]: row for row in latest}
    result = {}
    for op in Operation:
        row = decisions.get(op)
        covered = 0
        if not row:
            status = "нет действующего решения"
        elif not row["granted"]:
            status = "отозвано"
        elif row["ends_at"] <= now:
            status = "истекло"
        else:
            status = "разрешено"
            scope = docs if row["include_prior"] else docs.filter(
                observed_at__gte=max(row["starts_at"], row["recorded_at"]))
            covered = scope.count()
        result[op.value] = dict(operation=op.label, status=status, covered=covered)
    return result


def _inventory(source_id, observation_id):
    now = timezone.now()
    if not Source.objects.filter(pk=source_id).exists():
        raise ValueError("Источник не найден.")
    docs = Observation.objects.filter(source_id=source_id)
    if observation_id is not None:
        docs = docs.filter(pk=observation_id)
        if not docs.exists():
            raise ValueError("У источника нет такой редакции.")

    products = Product.objects.filter(pk__in=docs.values("product_id"))
    decisions = Decision.objects.filter(observation__in=docs)
    versions = Version.objects.filter(decision__in=decisions)
    current = Q(version__in=versions)
    previous = Q(previous_version__in=versions)
    notices = Notice.objects.filter(current | previous)
    watches = Watch.objects.filter(version__in=versions)
    # Договор может сравниваться с продуктом, отличным от его собственного.
    contracts = Contract.objects.filter(
        Q(product__in=products) | Q(pk__in=notices.values("contract_id"))
        | Q(pk__in=watches.values("contract_id")))
    others = Observation.objects.filter(product__in=products).exclude(pk__in=docs)
    other_versions = Version.objects.filter(decision__observation__in=others)
    legacy = Notice.objects.filter(kind="rate", previous_version__isnull=True)
    included = {}
    excluded = {}

    def group(section, label, count, reason):
        section[label] = {"count": count, "reason": reason}

    def add(label, count, reason):
        group(included, label, count, reason)

    def skip(label, count, reason):
        group(excluded, label, count, reason)

    n = docs.count()
    add("Observation", n, "Выбраны по источнику и, если указана, редакции. Включён архив.")
    add("raw", docs.exclude(raw="").count(), "Исходник или конверт с документом и ответом.")
    add("digest", docs.exclude(digest="").count(), "Отпечаток исходника.")
    add("terms", docs.exclude(terms={}).count(), "Нормализованные условия редакции.")
    add("evidence", docs.exclude(evidence={}).count(), "Цитаты и результаты разбора.")
    add("evidence.lines", docs.filter(evidence__has_key="lines").count(),
        "Повтор исходных строк внутри доказательств.")
    add("evidence.reply", docs.filter(evidence__has_key="reply").exclude(evidence__reply=None).count(),
        "Сохранённый ответ также возможен внутри raw.")
    add("Decision", decisions.count(), "Решение, редактор и обоснование связаны через observation.")
    add("Version", versions.count(), "Ставка и сроки связаны через decision.")
    add("Watch", watches.count(), "Точка сравнения ссылается на version.")
    add("Notice", notices.count(), "Объединение обеих ссылок без двойного счёта.")
    for label, condition, reason in [
        ("version", current, "Основная версия."),
        ("previous_version", previous, "Прежняя версия, включая переход на иной источник."),
        ("previous_bp", Q(previous_bp__isnull=False), "Сохранённая прежняя ставка."),
        ("delta_kop", Q(delta_kop__isnull=False), "Производная разница."),
        ("rate", Q(kind="rate"), "Изменение ставки."),
        ("gain", Q(kind="gain"), "Разница дохода."),
        ("read", Q(read=True), "Прочитано."),
        ("unread", Q(read=False), "Не прочитано."),
    ]:
        add("Notice." + label, notices.filter(condition).count(), reason)

    skip("SourcePermission", SourcePermission.objects.filter(source_id=source_id).count(),
         "Самостоятельный журнал оснований, включая ссылки на сотрудников.")
    skip("Source.legacy_policy", Source.objects.filter(pk=source_id, legacy_policy__isnull=False).count(),
         "Снимок старых настроек источника.")
    skip("Product", products.count(), "Общий справочник продуктов.")
    skip("Observation.same_source", others.filter(source_id=source_id).count(),
         "Другие редакции этого источника у выбранных продуктов.")
    skip("Observation.other_source", others.exclude(source_id=source_id).count(),
         "Совпадение продукта не доказывает происхождение от выбранного источника.")
    skip("Watch.other", Watch.objects.filter(version__in=other_versions).count(),
         "Опора на другую редакцию продукта.")
    skip("Notice.other", Notice.objects.filter(version__in=other_versions).exclude(previous)
         .filter(Q(kind="gain", previous_version__isnull=True, previous_bp__isnull=True)
                 | Q(kind="rate", previous_version__in=other_versions)).count(),
         "Другие редакции тех же продуктов без ссылок на выбранные версии.")
    skip("Contract", contracts.count(), "Договор принадлежит владельцу и имеет отдельное основание.")
    skip("PairCheck", PairCheck.objects.filter(product__in=products).count(),
         "Последняя попытка и успех для договора и продукта, без ссылки на редакцию.")
    skip("Contract.term_checked_at", contracts.filter(term_checked_at__isnull=False).count(),
         "Время проверки срока собственного договора.")
    skip("Profile", Profile.objects.filter(owner_id__in=contracts.values("owner_id")).count(),
         "Настройки владельцев связанных договоров.")
    skip("MaturityEvent", MaturityEvent.objects.filter(contract__in=contracts).count(),
         "Срок договора не зависит от источника.")
    skip("Notice.due", Notice.objects.filter(contract__in=contracts, kind="due",
         version__isnull=True, previous_version__isnull=True,
         previous_bp__isnull=True, delta_kop__isnull=True).count(), "Самостоятельное T−14.")

    return {
        "scope": {"source": source_id, "observation": observation_id},
        "note": "Связи, не указание на удаление. Счётчики пересекаются. covered — число редакций "
                "временного охвата отдельного допуска, без проверки остальных условий.",
        "permissions": _permissions(source_id, docs, now),
        "included": included, "excluded": excluded,
        "unknown": {
            "legacy_rate_same_product": legacy.filter(version__decision__observation__product__in=products).count(),
            "legacy_rate_without_version_global": legacy.filter(version__isnull=True).count(),
            "reason": "Без previous_version происхождение старой ставки неизвестно. "
                      "Основная ссылка учитывается отдельно. Без обеих ссылок указан общий счётчик.",
            "unchecked": [
                "Содержимое свободного текста, вложенных полей и совпадения без внешних ключей",
                "Файлы, эксперименты, временные данные, кэши, журналы и выгрузки",
                "Очереди, внешние обработчики и копии у третьих лиц",
                "Реплики, WAL, снимки, резервные копии и внешние архивы",
            ],
        },
    }


def inventory(source_id, observation_id=None):
    if connection.in_atomic_block or not connection.get_autocommit():
        raise RuntimeError("Отчёту нужна отдельная транзакция только для чтения.")
    with transaction.atomic(durable=True):
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        return _inventory(source_id, observation_id)
