"""Pure, deterministic tariff analysis. Output is never a publishable tariff."""
import re
from decimal import Decimal

from . import VERSION
from .ocr import assemble

FIELDS=("product","rate_bp","days","cap_kop","bonus_bp","balance","new_only",
        "subscription","no_topup","no_withdrawal")
TAGS={"вклад":("product","deposit"),"накопительный счёт":("product","savings"),
      "на ежедневный остаток":("balance","daily"),"на минимальный остаток":("balance","minimum"),
      "только новым клиентам":("new_only",True),"при подписке":("subscription",True),
      "пополнение запрещено":("no_topup",True),"снятие запрещено":("no_withdrawal",True)}
PATTERNS={
    "rate_bp":r"(?:(?:годовая|базовая) )?ставка (\d{1,3}(?:[,.]\d{1,2})?)\s*%",
    "bonus_bp":r"(?:надбавка|бонус|доплата) (\d{1,3}(?:[,.]\d{1,2})?)\s*п\.\s*п\.",
    "days":r"срок (\d+) дней",
    "cap_kop":r"лимит (\d{1,3}(?: \d{3})+|\d+) руб\.",
}


def parse(text):
    s=" ".join(text.lower().split()).removeprefix("*").strip()
    if s in TAGS:
        return TAGS[s]
    for key,pattern in PATTERNS.items():
        m=re.fullmatch(pattern,s)
        if m:
            value=int(Decimal(m[1].replace(" ","").replace(",","."))*(1 if key=="days" else 100))
            low,high={"days":(1,3650),"cap_kop":(1,10**15)}.get(key,(0,10000))
            if low<=value<=high:
                return key,value
    return None


def analyze(name,doc,ocr,mode="combined"):
    if mode not in ("combined","page_text","strip_text","layer"):
        raise ValueError("unknown method")
    rows=assemble(name,doc,ocr)
    return build(name,doc["pdf_sha256"],ocr.name,mode,rows)


def build(name,sha,provider,mode,rows):
    fields={k:dict(evidence=[],reasons=[],uncertain_lines=[]) for k in FIELDS}
    issues=[]
    for row in rows:
        i=row["line"]
        sources=["strip_text","page_text","layer"] if mode=="combined" else [mode]
        texts={s:row[s] for s in sources}
        recognized={s:parse(t) for s,t in texts.items()}
        valid={s:p for s,p in recognized.items() if p}
        unit_hint=any(re.search("надбавк|бонус|доплат",t,re.I) and not recognized[s]
                      for s,t in texts.items())
        if not valid:
            if not any(texts.values()):
                issues.append(dict(line=i,reason="unreadable_cell"))
            elif unit_hint:
                fields["bonus_bp"]["uncertain_lines"].append(i)
                issues.append(dict(line=i,reason="unit_not_verified"))
            elif not all(not t or "акци" in t.lower() for t in texts.values()):
                issues.append(dict(line=i,reason="unknown_text"))
            continue
        # Prefer a readable image. A stale hidden text layer cannot overrule it.
        chosen=next(iter(valid))
        key,value=valid[chosen]
        target=fields[key]
        if len(set(valid.values()))>1:
            target["reasons"].append("readings_disagree")
        if unit_hint:
            target["reasons"].append("unit_needs_check")
        if mode=="combined" and not any(s in valid for s in ("page_text","strip_text")):
            target["reasons"].append("layer_only")
        target["evidence"].append(dict(line=i,page=row["page"],row=row["row"],box=row["box"],
            value=value,quote=row[chosen],origin=chosen,confirmed_by=[s for s,p in valid.items()
                                                                    if p==(key,value)]))
    for field in fields.values():
        values=sorted({ev["value"] for ev in field["evidence"]})
        field["values"]=values
        field["reasons"]=sorted(set(field["reasons"]))
        if len(values)>1:
            status="conflict"
        elif field["uncertain_lines"] or (not values and issues):
            status="unreadable"
        elif not values:
            status="absent"
        elif field["reasons"]:
            status="review"
        else:
            status="found"
        field["status"]=status
    return dict(schema=VERSION,document=name,sha256=sha,provider=provider,
                method=mode,synthetic=True,publishable=False,requires_editor=True,
                fields=fields,rows=rows,issues=issues)


def compare(old,new):
    if old["schema"]!=VERSION or new["schema"]!=VERSION:
        raise ValueError("version")
    if old["document"].split("-")[0]!=new["document"].split("-")[0]:
        raise ValueError("different products")
    changes={}
    for k in FIELDS:
        a,b=old["fields"][k],new["fields"][k]
        if "unreadable" in (a["status"],b["status"]):
            state="unreadable"
        elif a["values"] and not b["values"]:
            state="disappeared"
        elif b["values"] and not a["values"]:
            state="appeared"
        elif a["values"]!=b["values"]:
            state="changed"
        elif a["status"]!=b["status"]:
            state="review_changed"
        else:
            state="unchanged" if a["values"] else "absent_both"
        changes[k]=dict(change=state,previous=a,current=b)
    def details(obj):
        return [dict(**issue,cell=obj["rows"][issue["line"]-1]) for issue in obj["issues"]]
    return dict(schema="tariff-diff/1.0",previous=old["document"],current=new["document"],
                hashes=[old["sha256"],new["sha256"]],changes=changes,
                issues=[details(old),details(new)],requires_editor=True,publishable=False)
