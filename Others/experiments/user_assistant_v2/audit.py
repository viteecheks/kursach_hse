"""Replay stored responses without network, audit attribution independently of routing."""
import json
import sys
from collections import Counter

from .assistant import TOPIC, SAFE
from .bench import ROOT, run, reference, summary
from .corpus import cases


def audit(mode):
    data = json.loads((ROOT / (mode + ".json")).read_text())
    rows = data["rows"]
    assert summary(rows) == data["summary"]
    calls = iter(data["meta"].get("calls", []))

    def replay(q, prev):
        call = next(calls)
        assert (q, prev) == (call["q"], call["prev"])
        try:
            return json.loads(call["raw"])
        except ValueError:
            return None

    new = run(mode, replay) if mode == "dolphin" else run(mode)
    assert next(calls, None) is None
    wrong_topic, unsupported, leaks, facts, wrong_ask = [], [], [], 0, []
    for c, row, again in zip(cases(), rows, new, strict=True):
        assert all(row[k] == v for k, v in again.items() if k != "ms")
        label = row["label"]
        if label == "ask" and c.gold != "ask":
            wrong_ask.append(c.q)
        if label not in TOPIC:
            continue
        facts += 1
        if c.gold == "blocked":
            leaks.append(c.q)
        if label != c.gold:
            wrong_topic.append(c.q)
        try:
            canonical = reference(c._replace(gold=label))
        except (TypeError, ValueError):
            unsupported.append(c.q)
            continue
        prefix = f"Сумма сценария — {c.amount} ₽. " if label in ("compare", "gain", "loss") else ""
        if row["answer"] not in (canonical, prefix + canonical):
            unsupported.append(c.q)

    report = dict(factual=facts, unsupported=unsupported, wrong_topic=wrong_topic,
                  leaked=leaks, unnecessary_ask=wrong_ask,
                  exact_by_topic=dict(Counter(r["gold"] for r in rows if r["correct"])),
                  topics=dict(Counter(c.gold for c in cases())),
                  calls=len(data["meta"].get("calls", [])))
    print(mode, report)
    return report


if __name__ == "__main__":
    modes = sys.argv[1:] or ["v1", "rules", "dolphin"]
    results = {m: audit(m) for m in modes}
    if not sys.argv[1:]:
        (ROOT / "audit.json").write_text(json.dumps(results, ensure_ascii=False, indent=1)+"\n")
