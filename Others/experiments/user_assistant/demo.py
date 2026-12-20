"""Synthetic server fixture and repeatable transcripts."""
from dataclasses import replace
from datetime import date, timedelta
from sys import argv

from domain.finance.fixed import SignedDeposit, FixedOffer
from domain.finance.scenario import scenario
from .dialog import Snapshot, State, Terms, Run, turn

DAY = date(2027, 3, 18)
END = date(2027, 4, 1)
OPS = frozenset(("current", "compare", "display", "history"))


def fixture(event="gain", bp=2500):
    fixed = Terms("Учебный лист Б", "v2", DAY, END, bp, True, OPS)
    daily = replace(fixed, source="Учебный лист С", product="С", schema="daily-balance", bp=850)
    promo = replace(fixed, source="Учебный лист П", product="П", schema="new-first-month", bp=1800)
    old = replace(fixed, version="v1", bp=1200, observed=DAY - timedelta(days=1))
    signed = SignedDeposit(date(2027, 3, 1), END, 10_000_000, 1000, 100)
    result = scenario(signed.principal_kop, signed.rate_bp, signed,
                      FixedOffer(END - timedelta(days=1), bp), DAY, END)
    run = Run("demo", "A", fixed, DAY, result)
    return Snapshot("demo", "A", True, END, fixed, daily, promo, old, run,
                    event, event != "gain" or result.result.delta_kop >= 5000, END if event == "due" else None)


def main():
    state = State()
    event = argv[1] if len(argv) > 1 else "gain"
    chat = event == "chat"
    script = ["подбор", "резерв", "месяц", "да", "вклад", "счёт", "промо",
              "сравни", "потери", "почему уведомление", "переведи деньги"]
    print("Синтетика · шаблоны · 18.03.2027 · без модели")
    if chat:
        print("Введите «подбор» или тему. Пустая строка завершает диалог.")
    for q in (iter(lambda: input("> "), "") if chat else script):
        if not chat:
            print(">", q)
        state, answer = turn("demo", q, state, DAY,
                             lambda _, topic: fixture("due" if topic == "срок" else "gain" if chat else event))
        print(answer["text"])


if __name__ == "__main__":
    main()
