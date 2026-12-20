"""Переразмещение без повторного вложения после окончания короткого вклада."""
from dataclasses import dataclass, replace
from datetime import date, timedelta

from .daily import daily_interest_kop
from .fixed import Comparison, FixedOffer, SignedDeposit, _payout, compare


@dataclass(frozen=True)
class Scenario:
    result: Comparison
    lost_kop: int
    idle_days: int


def scenario(principal: int, rate: int, signed: SignedDeposit | None,
             offer: FixedOffer, today: date, horizon: date) -> Scenario:
    if horizon <= today or offer.maturity <= today:
        raise ValueError("Нужна будущая дата окончания.")
    idle = (horizon - offer.maturity).days
    if idle < 0:
        raise ValueError("Новый вклад закончится позже общей даты.")
    if signed is None:
        # Счёт с постоянным остатком. Доход до сегодня одинаков в обоих сценариях.
        keep = daily_interest_kop(today + timedelta(days=1), horizon, principal, rate, {})
        new = _payout(principal, offer.rate_bp, (offer.maturity - today).days)
        return Scenario(Comparison(horizon, keep, 0, new), 0, idle)
    if signed.maturity != horizon:
        raise ValueError("Для вклада нужна дата погашения договора.")
    base = compare(signed, FixedOffer(horizon, offer.rate_bp), today)
    accrued = _payout(signed.principal_kop, signed.rate_bp, (today - signed.opened).days)
    if idle:
        new = _payout(signed.principal_kop + base.early_interest_kop, offer.rate_bp,
                      (offer.maturity - today).days)
        base = replace(base, new_interest_kop=new)
    return Scenario(base, max(0, accrued - base.early_interest_kop), idle)
