import json
import re
from decimal import Decimal

from local import LABELS, ROOT, fingerprint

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


def read(name):
    return json.loads((ROOT / (name + ".json")).read_text())


def save(name, data):
    (ROOT / (name + ".json")).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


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


def gold(lines, annotation):
    entries = []
    for label, items in annotation.items():
        if label not in RULES:
            raise ValueError(label)
        for row in items if isinstance(items[0], list) else [items]:
            i = row[0]
            value = row[1] if len(row) == 2 else True if label in FLAGS else label
            entries.append((field(label), value, i, lines[i-1]))
    return pack(entries)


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


def schema():
    def obj(props):
        return dict(type="object", properties=props, required=list(props), additionalProperties=False)
    props = {}
    for k in FIELDS:
        value = (dict(type="integer", minimum=LIMITS[k][0], maximum=LIMITS[k][1])
                 if k in LIMITS else {"const": True} if k in FLAGS else dict(enum=GROUPS[k]))
        entry = obj(dict(value=value, line=dict(type="integer", minimum=1),
                         quote=dict(type="string", minLength=1)))
        props[k] = obj(dict(status=dict(enum=["missing","found","conflict"]),
                            evidence=dict(type="array", items=entry)))
        props[k]["oneOf"] = [dict(properties=dict(status={"const": status},
                                                  evidence=bounds)) for status, bounds in
                             [("missing", dict(maxItems=0)), ("found", dict(minItems=1,maxItems=1)),
                              ("conflict", dict(minItems=2))]]
    return {"$schema": "https://json-schema.org/draft/2020-12/schema", **obj(props)}


def score(ref, predictions):
    counts = {k: [0, 0] for k in FIELDS + ["all", "present", "missing", "conflict", "documents"]}
    errors = []
    for name, expected in ref.items():
        got = predictions[name]["candidate"]
        counts["documents"][1] += 1
        counts["documents"][0] += got == expected
        for k, item in expected.items():
            ok = got is not None and got[k] == item
            for group in [k, "all", "missing" if item["status"] == "missing" else "present"] + (
                    ["conflict"] if item["status"] == "conflict" else []):
                counts[group][0] += ok
                counts[group][1] += 1
            if not ok:
                errors.append([name, k, item, got[k] if got else None])
    return dict(counts=counts, errors=errors)


def main():
    save("schema", schema())
    methods = ["rules"]
    if (ROOT / "responses.json").exists():
        cached = read("responses")
        require(cached["inputs"] == fingerprint())
        methods.append("dolphin")
    results = {}
    for split in ("dev", "check"):
        docs = read(split)
        results[split] = {}
        for method in methods:
            predictions = {}
            for name, lines in docs.items():
                try:
                    labels = rules(lines) if method == "rules" else json.loads(cached["answers"][name]["raw"])
                    candidate, rejected = extract(lines, labels)
                    validate(candidate, lines)
                    predictions[name] = dict(candidate=candidate, rejected=rejected)
                except ValueError as exc:
                    if method == "rules":
                        raise
                    predictions[name] = dict(candidate=None, error=str(exc))
            ref = {name: gold(lines, read("gold")[name]) for name, lines in docs.items()}
            for name in docs:
                validate(ref[name], docs[name])
            report = score(ref, predictions)
            print(split, method, report["counts"], [x[:2] for x in report["errors"]])
            results[split][method] = dict(**report, predictions=predictions)
    save("results", results)


if __name__ == "__main__":
    main()
