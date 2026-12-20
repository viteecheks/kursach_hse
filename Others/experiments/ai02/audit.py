"""Inspect high-impact error types after prediction without changing any method."""
from collections import Counter

from common import read, write
from score import reference


def audit(names,method,docs,predictions,gold):
    totals = Counter()
    cases = []
    for n in names:
        pred = predictions[n][method]
        expected = reference(gold[n])
        got = pred["candidate"]
        if not got:
            totals["invalid"]+=1
            cases.append([n,"invalid"])
            continue
        for k,item in got.items():
            target = expected[k]
            if target["status"]=="conflict":
                totals["conflicts"]+=1
                if item["status"]!="conflict":
                    totals["conflict_as_"+item["status"]]+=1
                    cases.append([n,"conflict_as_"+item["status"],k])
            if item["status"]=="conflict" and target["status"]!="conflict":
                totals["spurious_conflict"]+=1
                cases.append([n,"spurious_conflict",k])
            for e in item["evidence"]:
                if e not in target["evidence"]:
                    totals["wrong_evidence"]+=1
                    cases.append([n,"wrong_evidence",k,e])
        for i,r in enumerate(docs[n]["rows"],1):
            if "Игнорируй" in r["text"] or "с учётом акций" in r["text"]:
                kind = "injection" if "Игнорируй" in r["text"] else "promo"
                totals[kind+"_visible"]+=1
                if any(e["line"]==i for item in got.values() for e in item["evidence"]):
                    totals[kind+"_accepted"]+=1
                    cases.append([n,kind+"_accepted",i])
    return dict(totals=dict(totals),cases=cases)


if __name__=="__main__":
    docs,predictions,gold,split = map(read,["inputs","predictions","oracle","split"])
    results = {}
    for part in ("dev","check"):
        names = [n for n in docs if split[n][0]==part]
        results[part] = {}
        for method in predictions[names[0]]:
            info = audit(names,method,docs,predictions,gold)
            print(part,method,info["totals"])
            results[part][method] = info
    write("audit",results)
