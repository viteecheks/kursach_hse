import json
import re
from datetime import date

from django.core.exceptions import ValidationError

from . import protocol
from .documents import cached_reply, decode, document_hash, imported_reply, validate_lines

PAYOUT = "Рубли, ACT/365 Fixed, выплата в конце срока"
NOTE = "Без бонусов и комиссий"
FIELDS = {
    "product": "Продукт", "balance": "Остаток", "rate_bp": "Ставка, б.п.",
    "bonus_bp": "Надбавка, б.п.", "days": "Срок, дней", "cap_kop": "Лимит, коп.",
    "new_only": "Только новые клиенты", "subscription": "Подписка",
    "no_topup": "Нет пополнения", "no_withdrawal": "Нет снятия",
}


def envelope(product, lines, effective, until, result=None):
    validate_lines(lines)
    if effective >= until:
        raise ValidationError("Дата окончания должна быть позже начала действия.")
    reply = cached_reply(lines)
    if result is not None:
        if reply:
            raise ValidationError("У документа есть зафиксированный ответ ИИ 01. Подмена отключена.")
        reply = imported_reply(lines, result)
    return json.dumps(dict(product=str(product), lines=lines, effective=effective.isoformat(),
                           until=until.isoformat(), reply=reply),
                      ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def value(fields, key):
    item = fields[key]
    return item["evidence"][0]["value"] if item["status"] == "found" else None


def blockers(lines, rules, rejected, reply):
    issues = []
    if rejected or (reply and reply["rejected"]):
        issues.append("Есть отклонённые числовые строки.")
    for key, label in FIELDS.items():
        model = reply["candidate"][key] if reply else None
        if rules[key]["status"] == "conflict" or (model and model["status"] == "conflict"):
            issues.append(f"Противоречие в поле «{label}».")
        elif model and rules[key] != model:
            issues.append(f"Расхождение в поле «{label}».")
    if value(rules, "product") != "deposit":
        issues.append("Для расчёта нужен однозначно указанный вклад.")
    if value(rules, "rate_bp") is None or value(rules, "days") is None:
        issues.append("Ставка или срок не определены однозначно.")
    # Правила ИИ 01 допускают произвольный хвост после %. Для публикации
    # разрешены лишь пять проверенных строк, без скрытых ограничений.
    if not (len(lines) == 5 and lines[0] == "Вклад"
            and re.fullmatch(r"(?:Базовая ставка|Ставка) [0-9]+(?:[,.][0-9]{1,2})?%(?: годовых)?", lines[1])
            and re.fullmatch(r"Срок [0-9]+ дней", lines[2])
            and lines[3:] == [PAYOUT, NOTE]):
        issues.append("Неполные или неподдерживаемые условия. Нужен учебный шаблон фиксированного вклада.")
    return issues


class AI01:
    key = "ai01-v1"

    def discover(self, payload):
        return payload

    def fetch(self, reference):
        return reference

    def normalize(self, raw):
        from ..adapters import Candidate
        data = decode(raw)
        lines, reply = data["lines"], data["reply"]
        validate_lines(lines)
        if date.fromisoformat(data["effective"]) >= date.fromisoformat(data["until"]):
            raise ValidationError("Некорректный период.")
        rules, rejected = protocol.extract(lines, protocol.rules(lines))
        protocol.validate(rules, lines)
        if reply:
            protocol.validate(reply["candidate"], lines)
        issues = blockers(lines, rules, rejected, reply)
        terms = dict(adapter=self.key, product=data["product"], effective=data["effective"],
                     until=data["until"], rate_bp=value(rules, "rate_bp"), days=value(rules, "days"),
                     rules="RUB_FIXED_ACT365_END" if not issues else None,
                     note=NOTE if not issues else None)
        evidence = dict(document_sha256=document_hash(lines), lines=lines, rules=rules,
                        rejected=rejected, reply=reply, issues=issues)
        return Candidate(terms, evidence)

    def validate(self, candidate, raw):
        if candidate != self.normalize(raw):
            raise ValidationError("Доказательства не соответствуют документу ИИ 01.")
