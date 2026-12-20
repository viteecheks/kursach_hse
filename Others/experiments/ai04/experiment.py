"""Run all methods, lock predictions before consulting the synthetic oracle."""
import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path
from statistics import median

from tariff_review.core import FIELDS,analyze,compare
from tariff_review.jobs import validate
from tariff_review.ocr import Replay

MODES=("layer","page_text","strip_text","combined")


def read(key):
    return json.loads(Path(key+".json").read_text())


def save(key,data):
    file=Path(key+".json")
    file.parent.mkdir(exist_ok=True,parents=True)
    file.write_text(json.dumps(data,ensure_ascii=False,indent=1)+"\n")


def expected(rows):
    values={k:set() for k in FIELDS}
    for r in rows:
        if r and r[1]:
            values[r[1]].add(r[2])
    return {k:sorted(v) for k,v in values.items()}


def evaluate(ids,pred,truth):
    counts={}
    errors=[]
    def add(k,yes):
        counter=counts.setdefault(k,[0,0])
        counter[0]+=int(yes)
        counter[1]+=1
    for n in ids:
        doc=pred[n]
        exp=expected(truth[n])
        conflicts={k for k,v in exp.items() if len(v)>1}
        raised={k for k,v in doc["fields"].items() if v["status"]=="conflict"}
        review=bool(doc["issues"] or any(v["status"] in ("review","conflict","unreadable")
                                       for v in doc["fields"].values()))
        faulty=any(r is None for r in truth[n]) or any(r["layer"]=="Ставка 99%" for r in doc["rows"])
        if not conflicts:
            add("false_conflict_docs",bool(raised))
            add("extra_review_docs",review)
            if not faulty:
                add("extra_review_intact_docs",review)
        else:
            add("conflict_docs",conflicts<=raised)
        exact=True
        for key,val in exp.items():
            item=doc["fields"][key]
            ok=val==item["values"]
            exact &= ok
            add("all",ok)
            if val:
                add("present",ok)
            if key=="bonus_bp":
                add("bonus",ok)
            if key in conflicts:
                add("conflict_recall",key in raised)
                add("conflict_exact",ok)
            else:
                add("false_conflict_fields",key in raised)
            if not ok:
                errors.append(dict(doc=n,field=key,expected=val,got=item["values"],status=item["status"]))
            for ev in item["evidence"]:
                gold=truth[n][ev["line"]-1]
                add("quotes",bool(gold and gold==[ev["quote"],key,ev["value"]]))
        add("exact_docs",exact)
    return dict(counts=counts,errors=errors)


def run(engine):
    ocr=Replay(engine+".json")
    inputs=read("inputs")
    methods={m:{} for m in MODES}
    for n,d in inputs.items():
        if hashlib.sha256(Path("pdf",n+".pdf").read_bytes()).hexdigest()!=d["pdf_sha256"]:
            raise ValueError("changed PDF")
        for m in MODES:
            doc=analyze(n,d,ocr,m)
            methods[m][n]=doc
        validate(doc,n,d["pdf_sha256"])
        save(engine+"/packages/"+n,doc)
    diffs={}
    for n,doc in methods["combined"].items():
        if not n.endswith("-1"):
            previous=n[:-1]+str(int(n[-1])-1)
            diffs[n]=compare(methods["combined"][previous],doc)
    save(engine+"/diffs",diffs)
    split,truth=read("split"),read("gold")
    groups={tag:[n for n,t in split.items() if tag in (t["part"],t["layout"])]
            for tag in ("dev","check","program","channel")}
    groups.update({key:[n for n in groups["check"] if split[n]["conflict"]==is_conflict]
                   for key,is_conflict in [("clean",False),("conflict",True)]})
    out={group:{mode:evaluate(ids,pred,truth) for mode,pred in methods.items()}
         for group,ids in groups.items()}
    for group in ("clean","conflict","check"):
        for mode,stats in out[group].items():
            print(group,mode,stats["counts"])
    save(engine+"/metrics",out)
    times={}
    for mode in ("strip","page"):
        values=[p["seconds"] for img,p in ocr.pages.items() if img.endswith(mode+".png")]
        times[mode]=dict(n=len(values),seconds=sum(values),median=median(values),maximum=max(values))
    save(engine+"/times",times)


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("engine",choices=["vision","tesseract"],default="vision",nargs="?")
    run(cli.parse_args().engine)
