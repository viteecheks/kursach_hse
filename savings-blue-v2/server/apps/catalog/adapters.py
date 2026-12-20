"""Локальный контракт v1. Исходные строки служат доказательствами полей."""

from dataclasses import dataclass
from datetime import date
from typing import Protocol

from django.core.exceptions import ValidationError

from .ai01.adapter import AI01


@dataclass(frozen=True)
class Candidate:
    terms: dict
    evidence: dict


class Adapter(Protocol):
    key: str

    def discover(self, payload: str) -> str: ...
    def fetch(self, reference: str) -> str: ...
    def normalize(self, raw: str) -> Candidate: ...
    def validate(self, candidate: Candidate, raw: str) -> None: ...


class LocalFixed:
    key = "local-fixed-v1"
    fields = {"product", "effective", "until", "days", "rate_bp", "rules", "note"}

    def discover(self, payload: str) -> str:
        # Ручной ввод передаёт одну редакцию целиком, без ссылок на файлы.
        if not payload.strip():
            raise ValidationError("Пустая редакция.")
        return payload

    def fetch(self, reference: str) -> str:
        return reference.replace("\r\n", "\n")

    def validate(self, candidate: Candidate, raw: str) -> None:
        if candidate != self.normalize(raw):
            raise ValidationError("Поля или подтверждения не совпадают с документом.")

    def normalize(self, raw: str) -> Candidate:
        terms, evidence = {}, {}
        for line in raw.splitlines():
            key, sep, value = line.partition("=")
            if not sep or key not in self.fields or key in terms or not value.strip():
                raise ValidationError("Неизвестное, повторное или пустое поле.")
            terms[key] = value.strip()
            evidence[key] = line
        if terms.keys() != self.fields:
            raise ValidationError("Неполный документ, проверьте сноску и остальные поля.")
        try:
            for key in ("effective", "until"):
                terms[key] = date.fromisoformat(terms[key]).isoformat()
            if date.fromisoformat(terms["effective"]) >= date.fromisoformat(terms["until"]):
                raise ValueError
            for key in ("rate_bp", "days"):
                if not terms[key].isascii() or not terms[key].isdigit():
                    raise ValueError
                terms[key] = int(terms[key])
            if not (0 <= terms["rate_bp"] <= 10000 and 1 <= terms["days"] <= 3650):
                raise ValueError
        except ValueError as exc:
            raise ValidationError("Проверьте даты, срок в днях и ставку в б.п.") from exc
        terms["adapter"] = self.key
        return Candidate(terms, evidence)


ADAPTERS: dict[str, Adapter] = {LocalFixed.key: LocalFixed(), AI01.key: AI01()}
