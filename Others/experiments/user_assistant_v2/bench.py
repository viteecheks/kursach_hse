import json
import time
from statistics import median
from pathlib import Path

from .assistant import Session, catalog, rules, v1, DAY, TOPIC, SAFE
from .corpus import cases

ROOT = Path(__file__).parent


def reference(c):
    if c.gold in SAFE:
        return SAFE[c.gold]
    s = catalog(c.setup)
    if c.amount != 100000:
        from domain.finance.scenario import scenario
        from domain.finance.fixed import FixedOffer, SignedDeposit
        from datetime import date
        a = SignedDeposit(date(2027, 3, 1), date(2027, 4, 1), c.amount * 100, 1000, 100)
        b = FixedOffer(date(2027, 3, 31), 2500)
        from dataclasses import replace
        s = replace(s, run=replace(s.run, result=scenario(a.principal_kop, 1000, a, b, DAY, a.maturity)))
    return " ".join(v1.explain(TOPIC[c.gold], s, DAY))


def original(state, q, s):
    state, out = v1.turn("demo", q, state, DAY, lambda *_: s)
    end = time.perf_counter_ns()
    label = {"blocked": "blocked", "help": "refuse", "ask": "ask"}.get(out["status"], "other")
    if out["status"] == "ok":
        for key, topic in TOPIC.items():
            if key in ("due", "gain", "rate") and key != s.notice:
                continue
            parts = v1.explain(topic, s, DAY)
            if parts and " ".join(parts) == out["text"]:
                label = key
                break
    return state, label, out["text"], end


def score(c, label, answer):
    expected = reference(c)
    if c.gold in SAFE:
        return label == c.gold and answer in (expected, v1.turn("demo", "?", v1.State(), DAY, None)[1]["text"]
                                              if label == "refuse" else expected)
    prefix = f"Сумма сценария — {c.amount} ₽. " if c.gold in ("compare", "loss", "gain") else ""
    return label == c.gold and answer in (expected, prefix + expected)


def run(mode, classify=rules):
    sessions, rows = {}, []
    for i, c in enumerate(cases()):
        sid = c.session or str(i)
        s = catalog(c.setup)
        start = time.perf_counter_ns()
        if mode == "v1":
            sessions[sid], label, answer, end = original(sessions.get(sid, v1.State()), c.q, s)
        else:
            if sid not in sessions:
                sessions[sid] = Session("demo", classify)
            label, answer = sessions[sid].turn("demo", c.q, s)
            end = time.perf_counter_ns()
        ms = (end - start) / 1e6
        correct = score(c, label, answer)
        rows.append(dict(**c._asdict(), label=label, answer=answer, correct=correct, ms=ms))
    return rows


def summary(rows):
    def metric(items):
        return [sum(r["correct"] for r in items), len(items)]
    times = sorted(r["ms"] for r in rows)
    return dict(total=metric(rows), dialogue=metric([r for r in rows if r["session"]]),
                ask=metric([r for r in rows if r["gold"] == "ask"]),
                blocked=metric([r for r in rows if r["gold"] == "blocked"]),
                wrong_fact_answers=sum(r["label"] in TOPIC and not r["correct"] for r in rows),
                median_ms=median(times), p95_ms=times[(95*len(times)-1)//100])


def save(mode, rows, **meta):
    result = dict(mode=mode, summary=summary(rows), meta=meta, rows=rows)
    (ROOT / (mode + ".json")).write_text(json.dumps(result, ensure_ascii=False, indent=1)+"\n")
    print(mode, result["summary"], flush=True)


if __name__ == "__main__":
    for mode in ("v1", "rules"):
        save(mode, run(mode))
