"""Post-run experiment. Use model only on unresolved turns with independent cues."""
import json
import re

from .assistant import rules, Session, catalog
from .bench import ROOT, run, summary

# Independent lexical evidence is required before the model can add a topic.
CUES = {
    "daily": "ежеднев|накоп|остат",
    "promo": "нович|бонус|первый месяц",
    "compare": "одной дате|обоих случаях",
    "loss": "прошлые дни|раньше срока",
    "due": "две недели|заранее",
    "rate": "новой ставке|тарифе|версии",
}


def gated(predict):
    def route(q, prev):
        base = rules(q, prev)
        if base != "ask":
            return base
        candidates = [key for key, pattern in CUES.items() if re.search(pattern, q)]
        if len(candidates) != 1:
            return "ask"
        proposal = predict(q, prev)
        return candidates[0] if proposal == candidates[0] else "ask"
    return route


def chat(predict):
    session = Session("demo", gated(predict))
    print("Только вымышленные вопросы без личных данных. Пустая строка завершает диалог.")
    for q in iter(lambda: input("> "), ""):
        print(session.turn("demo", q, catalog("ok"))[1])


def replay():
    data = json.loads((ROOT / "dolphin.json").read_text())
    calls = {(c["q"], c["prev"]): c for c in data["meta"]["calls"]}
    used = []

    def recorded(q, prev):
        match = calls[q, prev]
        used.append(match["q"])
        return json.loads(match["raw"])

    rows = run("replay", gated(recorded))
    report = {k:v for k,v in summary(rows).items() if not k.endswith("_ms")}
    report.update(reused=used, errors=[r["q"] for r in rows if not r["correct"]])
    # Same post-hoc lexicon with no model. Isolate the value of the extra rules.
    def expanded(q, prev):
        matches = [key for key, pattern in CUES.items() if re.search(pattern, q)]
        return matches[0] if len(matches) == 1 else "ask"
    control = run("expanded", gated(expanded))
    report["expanded_rules"] = {k:v for k,v in summary(control).items() if not k.endswith("_ms")}
    return report


if __name__ == "__main__":
    report = replay()
    print(report)
    (ROOT / "replay.json").write_text(json.dumps(report, ensure_ascii=False, indent=1)+"\n")
