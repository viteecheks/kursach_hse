"""Офлайн-модель одного учебного тарифа с немедленным вступлением в силу."""

import hashlib
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

FIXTURES = Path(__file__).resolve().parents[2] / "tests" / "fixtures"


@dataclass(frozen=True)
class Terms:
    rate_bp: int
    footnote: str


def extract(raw: bytes) -> Terms:
    lines = [" ".join(line.split()) for line in raw.decode().splitlines() if line.strip()]
    if len(lines) != 2:
        raise ValueError("Нужны ровно одна ставка и одна сноска")
    rate = re.fullmatch(r"Ставка: ([0-9]+),([0-9]{2})%", lines[0])
    if not rate or not lines[1].startswith("* "):
        raise ValueError("Неизвестный формат ставки или сноски")
    return Terms(int(rate[1]) * 100 + int(rate[2]), lines[1][2:])


@dataclass(frozen=True)
class Period:
    start: date  # До начала следующего периода, не включая его.
    snapshot: str
    terms: Terms
    evidence: tuple[tuple[str, str], ...]


class Catalog:
    def __init__(self):
        self.snapshots: dict[str, bytes] = {}
        self.observations: dict[date, str] = {}
        self.periods: list[Period] = []

    def observe(self, day: date, raw: bytes) -> str:
        key = hashlib.sha256(raw).hexdigest()
        if day in self.observations and self.observations[day] != key:
            raise ValueError("Конфликт снимков на одну дату")
        self.snapshots.setdefault(key, raw)
        self.observations[day] = key
        return key

    def publish(self, day: date, *, approved_snapshot: str | None = None,
                evidence: dict[str, str] | None = None) -> tuple[str, ...]:
        key = self.observations[day]
        if approved_snapshot != key:
            raise ValueError("Нет одобрения редактора для данного снимка")
        terms = extract(self.snapshots[key])
        expected = {
            "rate_bp": f"Ставка: {terms.rate_bp // 100},{terms.rate_bp % 100:02d}%",
            "footnote": f"* {terms.footnote}",
        }
        if evidence != expected:
            raise ValueError("Требуются точные нормализованные цитаты по обоим полям")
        if day != max(self.observations):
            raise ValueError("Устаревшее наблюдение")
        previous = self.periods[-1].terms if self.periods else None
        changed = tuple(field for field in expected
                        if previous is None or getattr(previous, field) != getattr(terms, field))
        if changed:
            self.periods.append(Period(day, key, terms, tuple(expected.items())))
        return changed


# Отдельный учебный эталон для имитации проверки редактором.
QUOTES = {
    "A": {"rate_bp": "Ставка: 10,00%", "footnote": "* Бонус действует 30 дней."},
    "B": {"rate_bp": "Ставка: 10,50%", "footnote": "* Бонус действует 15 дней."},
}


def replay(catalog: Catalog) -> list[str]:
    report = []
    for index, name in enumerate("AABA", 1):
        day = date(2026, 1, index)
        raw = (FIXTURES / f"{name}.txt").read_bytes()
        key = catalog.observe(day, raw)
        if day < max(catalog.observations):
            continue
        changes = catalog.publish(day, approved_snapshot=key, evidence=QUOTES[name])
        summary = ", ".join(changes) or "без изменений"
        report.append(f"{day} {name} {summary}")
    return report


if __name__ == "__main__":
    catalog = Catalog()
    print(*replay(catalog), sep="\n")
    print(f"Наблюдений: {len(catalog.observations)}, снимков: {len(catalog.snapshots)}, "
          f"периодов: {len(catalog.periods)}")
