"""Blank blinded sheets and independent agreement. Never reads oracle or predictions."""
import argparse
import csv
import json
import random
from collections import Counter
from pathlib import Path

from common import read, v1, write

HEADER = ["id","field","status","evidence_json","comment"]
STATUSES = ("found","missing","conflict","unclear")


def prepare(split):
    names = sorted(n for n,(s,_) in read("split").items() if s==split)
    for who,seed in (("A",113),("B",821)):
        order = names.copy()
        random.Random(seed).shuffle(order)
        with Path(f"blank_{split}_{who}.csv").open("x",encoding="utf-8-sig",newline="") as f:
            w = csv.writer(f)
            w.writerow(HEADER)
            for name in order:
                w.writerows([name,k,"","",""] for k in v1.FIELDS)


def parse(row):
    key = row["field"]
    status = row["status"]
    if status not in STATUSES or key not in v1.FIELDS:
        raise ValueError("status or field")
    evidence = json.loads(row["evidence_json"] or "[]")
    v1.require(isinstance(evidence,list))
    if status=="unclear":
        v1.require(bool(row["comment"].strip()))
    else:
        v1.require(status==["missing","found","conflict"][min(len(evidence),2)])
    values = []
    checked = []
    for e in evidence:
        v1.require(set(e)=={"page","row","quote","value"})
        p,r,s,v = (e[k] for k in ("page","row","quote","value"))
        v1.require(type(p) is int and p in (1,2) and type(r) is int and 1<=r<=5)
        v1.require(isinstance(s,str) and bool(s.strip()) and v not in values)
        if key in v1.LIMITS:
            low,high = v1.LIMITS[key]
            v1.require(type(v) is int and low<=v<=high)
        elif key in v1.FLAGS:
            v1.require(v is True)
        else:
            v1.require(v in v1.GROUPS[key])
        values.append(v)
        checked.append((p,r,s,v))
    return status,sorted(checked)


def load_sheet(file,split):
    sheet = {}
    with open(file,encoding="utf-8-sig",newline="") as f:
        rows = csv.DictReader(f)
        v1.require(rows.fieldnames==HEADER)
        for row in rows:
            key = row["id"],row["field"]
            try:
                v1.require(key not in sheet)
                sheet[key] = parse(row)
            except (ValueError,TypeError,KeyError) as exc:
                raise ValueError(key) from exc
    required = {(n,k) for n,(s,_) in read("split").items() if s==split for k in v1.FIELDS}
    v1.require(sheet.keys()==required)
    return sheet


def compare(a,b):
    v1.require(a.keys()==b.keys() and len(a)>0)
    n = len(a)
    same = sum(a[key][0]==b[key][0] for key in a)
    ca,cb = [Counter(v[0] for v in sheet.values()) for sheet in (a,b)]
    chance = sum(ca[s]*cb[s] for s in STATUSES)/(n*n)
    disagreements = [dict(id=k[0],field=k[1],a=a[k],b=b[k]) for k in a if a[k]!=b[k]]
    return dict(n=n,exact=n-len(disagreements),status_matches=same,
                status_kappa=(same/n-chance)/(1-chance) if chance!=1 else None,
                differences=disagreements)


if __name__=="__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("split",choices=["dev","check"])
    cli.add_argument("sheets",nargs="*")
    args = cli.parse_args()
    if not args.sheets:
        prepare(args.split)
    elif len(args.sheets)==2:
        paths = [Path(s).resolve() for s in args.sheets]
        v1.require(paths[0]!=paths[1])
        write("agreement_"+args.split,compare(*(load_sheet(p,args.split) for p in paths)))
    else:
        cli.error("expected two independent sheets")
