"""Generate empty independent worksheets without consulting gold or candidates."""
import csv
import random
from pathlib import Path
from pipeline import load, v1


if __name__=="__main__":
    for who,seed in (("A",141),("B",232)):
        ids=sorted(n for n,t in load("split").items() if t[0]=="check")
        random.Random(seed).shuffle(ids)
        with Path("blank_"+who+".csv").open("x",encoding="utf-8-sig",newline="") as file:
            w=csv.writer(file)
            w.writerow(["document","field","status","evidence_json","comment"])
            w.writerows([n,k,"","",""] for n in ids for k in v1.FIELDS)
