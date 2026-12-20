"""Синтетический пример из первого спринта."""

from datetime import date

from .fixed import FixedOffer, SignedDeposit, compare

if __name__ == "__main__":
    end = date(2026, 6, 30)
    signed = SignedDeposit(date(2026, 1, 1), end, 10_000_000, 1600, 0)
    result = compare(signed, FixedOffer(end, 1800), date(2026, 4, 1))
    print(f"Доход к {result.horizon} до налога, коп.")
    print(f"Сохранение: {result.keep_interest_kop}")
    print(f"Переход: {result.switch_interest_kop}")
    print(f"Разница: {result.delta_kop} ({result.decision})")
