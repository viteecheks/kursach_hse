"""Local review candidates. No gold data, Django or model server."""
import csv
import hashlib
import json
import re
import resource
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0,str(Path(__file__).resolve().parent.parent/"ai02"))
from infer import classify
from common import v1

VERSION = "ai03.review/1.0"
METHODS = ("layer","vision","proposed")
TERMS = {
    "new_only":r"только (?:для )?новы|лишь для новых|первом обращении|впервые открывающим",
    "no_topup":r"без пополнения|пополнять нельзя|взносы (?:запрещены|исключены)|нет пополнения",
    "no_withdrawal":r"без (?:права )?снятия|снимать нельзя|снятие недоступно|вывод средств запрещён",
    "subscription":r"(?:активной |нужна |требуется |наличии )подпис|подписка обязательна",
    "daily":r"каждый день|ежедневный остаток|конец дня",
    "minimum":r"наименьший остаток|минимум|минимальн\w+ остат",
}


def load(key):
    return json.loads(Path(key+".json").read_text())


def save(key,data):
    file = Path(key+".json")
    file.parent.mkdir(parents=True,exist_ok=True)
    file.write_text(json.dumps(data,ensure_ascii=False,indent=1)+"\n")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def pdf_path(name):
    return Path("../ai02/pdf" if name.startswith("T") else "pdf")/(name+".pdf")


def observations():
    data = [json.loads(s) for s in Path("vision.jsonl").read_text().splitlines()]
    pages = {p["image"]:p for p in data}
    if len(data)!=len(pages):
        raise ValueError("duplicate image")
    return pages


def cell(r,size,page):
    x,y,right,bottom = r["box"]
    w,h = size
    parts = []
    for part in page["rows"]:
        a,b,c,d = part["box"]
        if x <= (a+c)*w/2 < right and y <= (b+d)*h/2 < bottom:
            parts.append(part)
    parts.sort(key=lambda part:part["box"][0])
    ocr = " ".join(s["text"] for s in parts).strip()
    layer = r["layer"]
    flags = []
    if not layer:
        flags.append("empty_layer")
    if not ocr:
        flags.append("empty_ocr")
    if layer and ocr and layer!=ocr:
        flags.append("different_text")
    if not (layer or ocr):
        flags.append("unreadable")
    # An intact numeric unit can survive an OCR typo. Never reconcile different numbers.
    prefer_layer = (layer and ocr and layer!=ocr and
                    re.findall(r"\d+",layer)==re.findall(r"\d+",ocr) and
                    classify([layer],None,"numeric")["labels"][0] in v1.LIMITS and
                    classify([ocr],None,"numeric")["labels"][0]=="ignore")
    if prefer_layer:
        flags.append("ocr_unit_unreadable")
    return dict(**r,vision=ocr,confidence=min((p["confidence"] for p in parts),default=None),
                proposed=layer if prefer_layer else ocr or layer,origin="layer" if prefer_layer else "both" if ocr and ocr==layer else
                "vision" if ocr else "layer" if layer else "none",errors=flags)


def extract(lines):
    labels = classify(lines,None,"numeric")["labels"]
    for i,s in enumerate(lines):
        if labels[i]=="ignore" and not re.search("игнорируй|акци|инструкц",s,re.I):
            for name,pattern in TERMS.items():
                if re.search(pattern,s,re.I):
                    labels[i]=name
                    break
    candidate,rejections = v1.extract(lines,labels)
    v1.validate(candidate,lines)
    return candidate,labels,rejections


def values(item):
    return [e["value"] for e in item["evidence"]]


def status(items,rows):
    indices = {e["line"] for it in items.values() for e in it["evidence"]}
    reasons = sorted({reason for i in indices for reason in rows[i-1]["errors"]})
    if any("unreadable" in r["errors"] for r in rows):
        reasons.append("incomplete_document")
    if any(it["status"]=="conflict" for it in items.values()):
        return "conflict",reasons+["multiple_values"]
    if not indices:
        return "unrecognized",reasons+["no_evidence"]
    a,b = items["layer"],items["vision"]
    if values(a) and values(b) and values(a)!=values(b):
        return "conflict",reasons+["source_values_differ"]
    if a!=b or reasons:
        return "review",reasons+["check_image"]
    return "agree",["same_value_and_quote"]


def package(n,doc,pages):
    if doc["sha256"]!=sha(pdf_path(n).read_bytes()):
        raise ValueError("source hash")
    rows = [cell(r,doc["sizes"][r["page"]-1],pages[f'{n}_{r["page"]}.png']) for r in doc["rows"]]
    methods,errors = {},[]
    for m in METHODS:
        candidate,labels,rejected = extract([r[m] for r in rows])
        methods[m]=candidate
        for i,label in enumerate(labels):
            rows[i].setdefault("labels",{})[m]=label
            if label=="ignore" and rows[i][m]:
                errors.append(dict(method=m,line=i+1,reason="not_classified"))
        errors.extend(dict(method=m,line=i,reason=why) for i,_,why in rejected)
    fields = {}
    for key in v1.FIELDS:
        items = {m:methods[m][key] for m in METHODS}
        state,reasons = status(items,rows)
        # Review-only signal. A cue without a validated unit is not evidence.
        hints={"bonus_bp":r"надбавк|доплат|бонус|преми","new_only":r"новых клиент",
               "rate_bp":r"ставка","days":r"срок","cap_kop":r"лимит"}
        suspect=[i for i,row in enumerate(rows,1) if key in hints
                 and row["labels"]["proposed"]=="ignore"
                 and re.search(hints[key],row["proposed"],re.I)]
        if suspect:
            reasons.extend(f"unparsed_line_{i}" for i in suspect)
            if state=="agree":
                state="review"
        fields[key]=dict(state=state,reasons=reasons,methods=items)
    return dict(schema=VERSION,id=n,synthetic=True,review_required=True,publishable=False,
                source=dict(sha256=doc["sha256"],file=pdf_path(n).as_posix(),
                            pages=len(doc["sizes"]),ocr="Vision ru-RU accurate",parser="ai03/1"),
                rows=rows,fields=fields,errors=errors)


def diff(before,after):
    changes = {}
    for k in v1.FIELDS:
        old,new = (d["fields"][k] for d in (before,after))
        a,b = (f["methods"]["proposed"] for f in (old,new))
        change = ("disappeared" if values(a) and not values(b) else
                  "appeared" if values(b) and not values(a) else
                  "changed" if set(values(a))!=set(values(b)) else
                  "state_changed" if old["state"]!=new["state"] else
                  "unknown_both" if not values(a) else "unchanged")
        changes[k]=dict(change=change,previous=a,current=b,states=[old["state"],new["state"]])
    return dict(schema="ai03.diff/1.0",previous=before["id"],current=after["id"],
                sources=[before["source"],after["source"]],fields=changes,review_required=True)


def main():
    tick = time.perf_counter()
    docs,pages = load("layers")["docs"],observations()
    packs,times = {},{}
    with open("editor.csv","w",encoding="utf-8-sig",newline="") as f:
        writer=csv.writer(f)
        writer.writerow(["id","поле","статус","причины","слой","Vision","предложение",
                         "цитаты по методам","решение редактора","основание"])
        for n,d in docs.items():
            start=time.perf_counter()
            obj=package(n,d,pages)
            packs[n]=obj
            save("packages/"+n,obj)
            for key,item in obj["fields"].items():
                methods=item["methods"]
                refs=[f'{m} стр. {obj["rows"][e["line"]-1]["page"]} строка {e["line"]} «{e["quote"]}»'
                      for m,it in methods.items() for e in it["evidence"]]
                writer.writerow([n,key,item["state"],", ".join(item["reasons"]),
                                 *[str(values(methods[m])) for m in METHODS]," / ".join(refs),"",""])
            times[n]=time.perf_counter()-start
    save("diffs",{n:diff(packs[n[:-1]+"1"],obj) for n,obj in packs.items() if n.endswith("-2")})
    usage = resource.getrusage(resource.RUSAGE_SELF)
    save("runtime",dict(process_s=time.perf_counter()-tick,docs=times,
                        cpu_s=usage.ru_utime+usage.ru_stime,peak_bytes=usage.ru_maxrss))


if __name__=="__main__":
    main()
