"""Сравнение двух фиксированных вкладов ACT/365 Fixed с выплатой в конце."""

from dataclasses import dataclass
from datetime import date
from decimal import Context, Decimal, ROUND_HALF_UP, localcontext


@dataclass(frozen=True, slots=True)
class SignedDeposit:
    opened: date
    maturity: date
    principal_kop: int
    rate_bp: int
    early_rate_bp: int | None


@dataclass(frozen=True, slots=True)
class FixedOffer:
    maturity: date
    rate_bp: int


@dataclass(frozen=True, slots=True)
class Comparison:
    horizon: date
    keep_interest_kop: int
    early_interest_kop: int
    new_interest_kop: int
    engine: str = "fixed-365-v1"
    tax: str = "excluded"

    @property
    def switch_interest_kop(self) -> int:
        return self.early_interest_kop + self.new_interest_kop

    @property
    def delta_kop(self) -> int:
        return self.switch_interest_kop - self.keep_interest_kop

    @property
    def decision(self) -> str:
        if self.delta_kop == 0:
            return "equal"
        return "switch" if self.delta_kop > 0 else "keep"


def _payout(principal_kop: int, rate_bp: int, days: int) -> int:
    # Начисление за (начало, конец]. Округление один раз при выплате.
    numerator = principal_kop * rate_bp * days
    with localcontext(Context(prec=len(str(numerator)) + 10, rounding=ROUND_HALF_UP)):
        return int((Decimal(numerator) / (10_000 * 365)).quantize(Decimal(1)))


def compare(contract: SignedDeposit | None, offer: FixedOffer, as_of: date) -> Comparison:
    """Переход в день закрытия с переносом всей выплаты на новый вклад."""
    if not isinstance(contract, SignedDeposit) or contract.early_rate_bp is None:
        raise ValueError("Неизвестны условия действующего договора или досрочная ставка")
    if not isinstance(offer, FixedOffer):
        raise ValueError("Ожидается фиксированный вклад с выплатой в конце срока")
    dates = (contract.opened, as_of, contract.maturity, offer.maturity)
    if any(type(day) is not date for day in dates):
        raise ValueError("Нужны календарные даты без времени")
    if not contract.opened < as_of < contract.maturity:
        raise ValueError("Дата перехода должна быть внутри срока договора")
    if offer.maturity != contract.maturity:
        raise ValueError("Для сравнения нужна общая дата погашения")
    if type(contract.principal_kop) is not int or contract.principal_kop <= 0:
        raise ValueError("Сумма должна быть положительным целым числом копеек")
    rates = (contract.rate_bp, contract.early_rate_bp, offer.rate_bp)
    if any(type(rate) is not int or rate < 0 for rate in rates):
        raise ValueError("Ставки задаются целыми неотрицательными базисными пунктами")

    principal = contract.principal_kop
    elapsed = (as_of - contract.opened).days
    remaining = (contract.maturity - as_of).days
    keep = _payout(principal, contract.rate_bp, elapsed + remaining)
    early = _payout(principal, contract.early_rate_bp, elapsed)
    new = _payout(principal + early, offer.rate_bp, remaining)
    return Comparison(contract.maturity, keep, early, new)
