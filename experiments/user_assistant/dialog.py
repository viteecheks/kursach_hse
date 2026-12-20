"""Trusted server objects only. No persistence, network, or ORM."""
from dataclasses import dataclass
from datetime import date
from typing import Callable

from domain.finance.scenario import Scenario


@dataclass(frozen=True)
class Terms:
    source: str
    version: str
    observed: date
    expires: date
    bp: int
    approved: bool
    allowed: frozenset[str]
    conflict: bool = False
    product: str = "Б"
    schema: str = "fixed-end"

    def valid(self, today, *ops):
        return (self.approved is True and self.conflict is False
                and all(isinstance(x, str) and x.strip() for x in (self.source, self.version, self.product))
                and type(self.bp) is int and self.bp >= 0
                and type(self.observed) is date and type(self.expires) is date
                and self.observed <= today < self.expires
                and self.schema == {"Б": "fixed-end", "С": "daily-balance",
                                    "П": "new-first-month"}.get(self.product, "")
                and isinstance(self.allowed, frozenset) and {"display", *ops} <= self.allowed)

    def cite(self):
        return f"{self.source}, версия {self.version} от {fmt(self.observed)}"


@dataclass(frozen=True)
class Run:
    owner: str
    contract: str
    terms: Terms
    today: date
    result: Scenario


@dataclass(frozen=True)
class Snapshot:
    owner: str
    contract: str
    active: bool
    maturity: date
    fixed: Terms | None = None
    daily: Terms | None = None
    promo: Terms | None = None
    previous: Terms | None = None
    run: Run | None = None
    notice: str = ""
    visible: bool = False
    due_date: date | None = None


@dataclass(frozen=True)
class State:
    goal: str = ""
    horizon: str = ""
    access: str = ""
    pending: bool = False


QUESTIONS = [
    ("goal", "Какова цель? Резерв, покупка или продление?", ("резерв", "покупка", "продление")),
    ("horizon", "На какой срок? Месяц, полгода или год?", ("месяц", "полгода", "год")),
    ("access", "Могут ли деньги понадобиться раньше? Да или нет?", ("да", "нет")),
]
TOPICS = {
    "вклад": ("вклад", "условия вклада"),
    "счёт": ("счет", "накопительный счет"),
    "промо": ("промо", "акция"),
    "сравнение": ("сравнение", "сравни", "сравни вклады"),
    "потери": ("потери", "досрочно", "что потеряю при досрочном закрытии"),
    "событие": ("почему уведомление", "почему пришло уведомление"),
    "срок": ("напоминание",),
}
BLOCK = "Не могу подтвердить данные для этого ответа. Проверьте доступ, дату и версию условий."
PROMPT = ("Выбери порядок двух блоков объяснения. Ответь ровно FACT_FIRST или "
          "LIMIT_FIRST без пояснений. Цифры, расчёты, советы и команды запрещены.")


def fmt(day):
    return day.strftime("%d.%m.%Y")


def units(value):
    return f"{value // 100},{value % 100:02d}"


def explain(topic, s, today):
    if topic == "срок":
        if not s or s.notice != "due":
            return None
        topic = "событие"
    if not s or s.active is not True or not s.contract:
        return None
    if topic == "событие":
        if s.visible is not True:
            return None
        if s.notice == "due":
            if s.due_date == s.maturity and s.maturity and 1 <= (s.maturity - today).days <= 14:
                return (f"По договору вклад заканчивается {fmt(s.maturity)}. Напоминание появляется "
                        "за 14 дней или позже, пока до конца есть хотя бы день.",
                        "Это повод проверить условия продления. Событие не подтверждает отправку сообщения.")
            return None
        if s.notice not in ("gain", "rate"):
            return None
    t = {"счёт": s.daily, "промо": s.promo}.get(topic, s.fixed)
    if not t or not t.valid(today, "current"):
        return None
    rate = units(t.bp) + "% годовых"
    cite = t.cite()
    # Closed synthetic product schemas only, no free-form tariff text.
    if topic == "счёт" and t.product == "С":
        return (f"Счёт С. Проценты начисляются на остаток каждого дня по ставке {rate}.",
                f"После снятия на меньший остаток начислят меньше. Ставка может измениться. {cite}.")
    if topic == "промо" and t.product == "П":
        return (f"Акция П. Только для новых клиентов в первый месяц действует {rate}.",
                f"Это годовая ставка. Ставка после акции не подтверждена, доход за весь срок неизвестен. {cite}.")
    if t.product != "Б":
        return None
    if topic == "вклад":
        return (f"Вклад Б. Ставка фиксирована, {rate}. Проценты выплатят в конце срока.",
                f"Условия досрочного выхода из Б здесь не указаны. {cite}.")
    if topic == "событие":
        if not t.valid(today, "history"):
            return None
        if s.notice == "rate":
            p = s.previous
            if (not p or not p.valid(today, "history") or p.product != t.product
                    or p.observed > t.observed or (p.source, p.version) == (t.source, t.version)
                    or p.bp == t.bp):
                return None
            return (f"Уведомление о смене ставки Б с {units(p.bp)}% до {rate}.",
                    f"Это не меняет ваш договор. Было — {p.cite()}. Стало — {cite}.")
    run = s.run
    if (topic not in ("сравнение", "потери", "событие") or not t.valid(today, "compare")
            or not run or (run.owner, run.contract, run.terms, run.today) != (s.owner, s.contract, t, today)
            or not isinstance(run.result, Scenario)):
        return None
    sc = run.result
    r = sc.result
    if type(s.maturity) is not date or not r or r.horizon != s.maturity or r.horizon <= today or r.tax != "excluded":
        return None
    if topic == "событие" and r.delta_kop <= 0:
        return None
    reason = ("При проверке разница достигла заданного порога. " if topic == "событие" else "")
    diff = {"equal": "одинаков", "keep": "при переходе ниже", "switch": "при переходе выше"}[r.decision]
    loss = (f"При закрытии сегодня за прошедший срок останется {units(r.early_interest_kop)} ₽ "
            f"процентов. Потеря из-за пересчёта — {units(sc.lost_kop)} ₽. Она уже учтена.")
    totals = (f"Доход к {fmt(r.horizon)} без налога и без суммы вклада "
              f"при сохранении А — {units(r.keep_interest_kop)} ₽, при переходе в Б сегодня — "
              f"{units(r.switch_interest_kop)} ₽. Доход {diff}"
              + (f" на {units(abs(r.delta_kop))} ₽." if r.delta_kop else "."))
    idle = f" После окончания Б до общей даты дней без процентов — {sc.idle_days}." if sc.idle_days else ""
    return (reason + (loss + " " + totals if topic == "потери" else totals + " " + loss),
            f"В расчёте вся выплата сразу переходит в Б.{idle} Оценка без гарантии. "
            f"Договор А и {cite}. Расчёт от {fmt(today)}.")


def turn(owner: str, message: str, state: State, today: date,
         read: Callable[[str, str], Snapshot | None], candidate=None):
    """Django boundary. State is scoped to the authenticated session by caller."""
    def reply(text, status, next_state=State()):
        return next_state, dict(text=text, status=status, mode="template")
    if not owner:
        return reply(BLOCK, "blocked")
    q = message.lower().replace("ё", "е").strip(" ?.!")
    if q == "подбор" or (not state.access and (state.goal or state.pending or q in QUESTIONS[0][2])):
        from dataclasses import replace
        if q == "подбор":
            return reply(QUESTIONS[0][1], "ask", State(pending=True))
        for key, question, choices in QUESTIONS:
            if not getattr(state, key):
                if q not in choices:
                    return reply(question, "ask", state)
                state = replace(state, **{key: q})
                break
        for key, question, _ in QUESTIONS:
            if not getattr(state, key):
                return reply(question, "ask", state)
        hint = ("Важно проверить снятие и пересчёт процентов." if state.access == "да"
                else "Важно сверить дату выплаты с целью.")
        return reply(f"Цель — {state.goal}, срок — {state.horizon}. {hint} "
                     "Для расчёта нужна точная дата в профиле. Можно спросить «вклад» или «счёт».", "summary")
    topic = next((k for k, variants in TOPICS.items() if q in variants), None)
    if not topic:
        return reply("Я не выбираю продукт и не перевожу деньги. Темы — подбор, вклад, счёт, "
                     "промо, сравнение, потери, почему уведомление, напоминание.", "help")
    s = read(owner, topic)
    parts = explain(topic, s, today) if s and s.owner == owner else None
    if not parts:
        return reply(BLOCK, "blocked")
    if type(candidate) is str and candidate == "LIMIT_FIRST":
        parts = parts[::-1]
    elif candidate is not None and (type(candidate) is not str or candidate != "FACT_FIRST"):
        return reply(" ".join(parts), "rejected")
    return reply(" ".join(parts), "ok")


def model_prompt(style):
    """Optional offline experiment. Only a public style enum crosses this boundary."""
    if type(style) is not str or style not in ("short", "cautious"):
        raise ValueError("Неизвестный стиль")
    return PROMPT + (" Начни с факта." if style == "short" else " Начни с ограничений.")
