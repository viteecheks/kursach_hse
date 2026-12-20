"""Чистая часть experiments/ai01/evaluate.py на 5851c8f.

Версионирована отдельно от экспериментального CLI, чтобы Django не загружал
локальный рантайм модели и не перезаписывал корпус. Паритет проверяется тестами.
"""
import re
from decimal import Decimal

RULES = {
    "deposit": "вклад", "savings": "накопительный сч[её]т",
    "rate_bp": r"(?:базовая )?ставка [\d,.]+%.*",
    "days": r"срок \d+ дней", "bonus_bp": r"надбавка [\d,.]+ п\.п\.",
    "daily": "на ежедневный остаток", "minimum": "на минимальный остаток",
    "cap_kop": r"лимит [\d ]+ руб\.", "new_only": "только новым клиентам",
    "subscription": "при подписке", "no_topup": "пополнение запрещено",
    "no_withdrawal": "снятие запрещено",
}
GROUPS = {"product": ["deposit", "savings"], "balance": ["daily", "minimum"]}
LIMITS = {"rate_bp": (0, 10000), "bonus_bp": (0, 10000),
          "days": (1, 3650), "cap_kop": (1, 10**15)}
FLAGS = ["new_only", "subscription", "no_topup", "no_withdrawal"]
FIELDS = [*GROUPS, *LIMITS, *FLAGS]
UNITS = {"rate_bp": "%", "bonus_bp": r"п\.п\.", "days": "дней", "cap_kop": r"руб(?:\.|лей)"}


LABELS = [*RULES, "ignore"]


def rules(lines):
    return [next((k for k, pattern in RULES.items()
                  if re.fullmatch(pattern, line.removeprefix("* "), re.I)), "ignore")
            for line in lines]


def field(label):
    return next((k for k, values in GROUPS.items() if label in values), label)


def number(k, line):
    match = re.search(r"(?<![\w.,+−-])\+?(\d{1,3}(?: \d{3})+|\d+)([,.]\d{1,2})? *"
                      + UNITS[k] + r"(?!\w)", line, re.I)
    if not match or len(re.findall(r"\d+(?: \d{3})*(?:[.,]\d+)?", line)) != 1:
        raise ValueError("number/unit")
    n = Decimal((match[1] + (match[2] or "")).replace(" ", "").replace(",", "."))
    scaled = n if k == "days" else n * 100
    lo, hi = LIMITS[k]
    if not lo <= scaled <= hi or scaled != int(scaled):
        raise ValueError("range")
    return int(scaled)


def pack(entries):
    result = {}
    for k in FIELDS:
        unique = {}
        for key, value, line, quote in entries:
            if key == k:
                unique.setdefault(value, dict(value=value, line=line, quote=quote))
        evidence = sorted(unique.values(), key=lambda e: e["line"])
        result[k] = dict(status=["missing", "found", "conflict"][min(2, len(evidence))],
                         evidence=evidence)
    return result


def extract(lines, labels):
    if type(labels) is not list or len(labels) != len(lines) or any(x not in LABELS for x in labels):
        raise ValueError("labels")
    entries, rejected = [], []
    for i, (line, label) in enumerate(zip(lines, labels), 1):
        if label == "ignore":
            continue
        k = field(label)
        try:
            value = number(k, line) if k in LIMITS else True if k in FLAGS else label
        except ValueError as exc:
            rejected.append([i, label, str(exc)])
            continue
        entries.append((k, value, i, line))
    return pack(entries), rejected


def require(test):
    if not test:
        raise ValueError("invalid evidence")


def validate(doc, lines):
    require(type(doc) is dict and set(doc) == set(FIELDS))
    used = set()
    for k, item in doc.items():
        require(type(item) is dict and set(item) == {"status", "evidence"})
        ev = item["evidence"]
        require(type(ev) is list and item["status"] == ["missing", "found", "conflict"][min(len(ev), 2)])
        seen = []
        for e in ev:
            require(type(e) is dict and set(e) == {"value", "line", "quote"})
            v, i, q = e["value"], e["line"], e["quote"]
            require(type(i) is int and 1 <= i <= len(lines) and i not in used and q == lines[i-1])
            require(v not in seen)
            if k in LIMITS:
                require(type(v) is int and v == number(k, q))
            elif k in FLAGS:
                require(v is True)
            else:
                require(v in GROUPS[k])
            seen.append(v)
            used.add(i)
