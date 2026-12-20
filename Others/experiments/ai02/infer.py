"""Prediction and review export. Inputs contain no gold labels or split."""
import csv
import hashlib
import json
import re
import time
from pathlib import Path

from common import fingerprint, read, texts, v1, write

CUES = {
    "deposit": r"вклад", "savings": r"накопительн",
    "minimum": r"миним|наименьш", "daily": r"ежеднев|каждый день|конец дня",
    "new_only": r"новы|впервые|первом",
    "subscription": r"подпис",
    "no_topup": r"пополн|взнос", "no_withdrawal": r"снят|снима|вывод",
}
BLOCK = re.compile(r"игнор|инструкц|укажи|до\s*\d+[.,\d]*\s*%|акци|реклам",re.I)


def hybrid(lines, rules, model):
    merged = []
    for line, base, proposed in zip(lines,rules,model):
        label = "ignore"
        if line and not BLOCK.search(line):
            # Always scan all rows, including repeats and footnotes.
            for field in v1.LIMITS:
                try:
                    v1.number(field,line)
                except ValueError:
                    continue
                label = field
                break
            else:
                if base != "ignore":
                    label = base
                elif proposed in CUES and re.search(CUES[proposed],line,re.I):
                    label = proposed
        merged.append(label)
    return merged


def classify(lines, raw, method):
    flags = []
    base = v1.rules(lines) if method != "dolphin" else None
    if method == "rules":
        labels = base
    elif method == "numeric":
        labels = hybrid(lines,base,["ignore"]*len(lines))
    else:
        try:
            labels = json.loads(raw)
            if (type(labels) is not list or len(labels)!=len(lines)
                    or any(x not in v1.LABELS for x in labels)):
                raise ValueError()
        except ValueError:
            if method == "dolphin":
                return dict(candidate=None,labels=[],flags=["invalid_model"])
            labels = ["ignore"]*len(lines)
            flags.append("invalid_model")
        if method == "hybrid":
            labels = hybrid(lines,base,labels)
    labels = [label if text else "ignore" for text,label in zip(lines,labels)]
    candidate,rejected = v1.extract(lines,labels)
    v1.validate(candidate,lines)
    for i,label,reason in rejected:
        flags.append(f"{i}:{label}:{reason}")
    return dict(candidate=candidate,labels=labels,flags=flags)


def predict(docs, cache=None):
    if cache is not None:
        v1.require(cache["inputs"]==fingerprint(docs) and cache["answers"].keys()==docs.keys())
    results = {}
    for name,doc in docs.items():
        lines = texts(doc)
        results[name] = {}
        for method in (["rules","numeric","dolphin","hybrid"] if cache else ["rules","numeric"]):
            raw = cache["answers"][name]["raw"] if cache else None
            start = time.perf_counter_ns()
            cpu = time.process_time_ns()
            prediction = classify(lines,raw,method)
            prediction["cpu_ns"] = time.process_time_ns()-cpu
            prediction["wall_ns"] = time.perf_counter_ns()-start
            results[name][method] = prediction
    return results


def display(field):
    if field is None:
        return "invalid"
    return field["status"]+" "+" | ".join(
        f'{e["value"]} @ {e["line"]}' for e in field["evidence"])


def export(docs, results):
    with open("editor.csv","w",encoding="utf-8-sig",newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["PDF","SHA256","поле","правила","Dolphin","гибрид","проверить",
                         "ячейки текущей редакции","решение редактора","обоснование"])
        for name,methods in results.items():
            doc = docs[name]
            flags = [f'{m}:{f}' for m,p in methods.items() for f in p["flags"]]
            blanks = [i for i,r in enumerate(doc["rows"],1) if not r["text"]]
            for k in v1.FIELDS:
                items = [(methods.get(m,{}).get("candidate") or {}).get(k)
                         for m in ("rules","dolphin","hybrid")]
                reasons = flags.copy()
                if items[0]!=items[1] or items[0]!=items[2]:
                    reasons.append("расхождение")
                if any(item and item["status"]=="conflict" for item in items):
                    reasons.append("конфликт")
                if blanks:
                    reasons.append("нет текста в PDF")
                ids = set(blanks)
                for item in items:
                    if item:
                        ids.update(e["line"] for e in item["evidence"])
                cells = []
                for i in sorted(ids):
                    r = doc["rows"][i-1]
                    cells.append(f'{i} стр. {r["page"]} ряд {r["row"]} {r["box"]} «{r["text"]}»')
                writer.writerow([f"pdf/{name}.pdf",doc["sha256"],k,*map(display,items),
                                 ", ".join(reasons or ["ручная сверка"]), " / ".join(cells),"",""])


if __name__ == "__main__":
    docs = read("inputs")
    for name, doc in docs.items():
        digest = hashlib.sha256((Path("pdf")/(name+".pdf")).read_bytes()).hexdigest()
        if digest != doc["sha256"]:
            raise ValueError(f"{name}: PDF changed, refresh inputs")
    results = predict(docs,read("responses") if Path("responses.json").exists() else None)
    write("predictions",results)
    export(docs,results)
