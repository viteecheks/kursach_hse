"""Учебный счёт ACT/365 Fixed, один период без капитализации."""

from datetime import date, timedelta
from decimal import Context, Decimal, ROUND_HALF_UP, localcontext
from collections.abc import Mapping


def daily_interest_kop(first: date, last: date, opening_kop: int, rate_bp: int,
                       changes_kop: Mapping[date, int]) -> int:
    """Обе даты включены. Чистые движения за день учитываются до фиксации остатка."""
    if type(first) is not date or type(last) is not date or first > last:
        raise ValueError("Некорректный расчётный период")
    if any(type(x) is not int or x < 0 for x in (opening_kop, rate_bp)):
        raise ValueError("Ожидаются неотрицательные целые копейки и базисные пункты")
    for day, value in changes_kop.items():
        if type(day) is not date or not first <= day <= last or type(value) is not int:
            raise ValueError("Некорректное движение средств")
    balance = opening_kop
    total = 0
    for offset in range((last - first).days + 1):
        balance += changes_kop.get(first + timedelta(days=offset), 0)
        if balance < 0:
            raise ValueError("Недостаточно средств")
        total += balance
    numerator = total * rate_bp
    with localcontext(Context(prec=len(str(numerator)) + 10, rounding=ROUND_HALF_UP)):
        return int((Decimal(numerator) / (10_000 * 365)).quantize(Decimal(1)))
