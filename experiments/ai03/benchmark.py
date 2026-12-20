"""Evaluation only. The oracle is never provided to the candidate generator."""
from collections import Counter

from pipeline import METHODS, classify, extract, load, observations, save, v1


def reference(rows):
    candidate=v1.pack([(k,v,i,text) for i,(text,k,v) in enumerate(rows,1) if k])
    v1.validate(candidate,[r[0] for r in rows])
    return candidate


def score(names,truth,previous):
    counts={}
    errors=[]
    reading=[]
    states=Counter()
    def add(method,key,ok):
        count=counts.setdefault(method,{}).setdefault(key,[0,0])
        count[0]+=int(ok)
        count[1]+=1
    for n in names:
        doc=load("packages/"+n)
        rows=doc["rows"]
        expected=reference(truth[n])
        perfect=extract([r[0] for r in truth[n]])[0]
        states.update(f["state"] for f in doc["fields"].values())
        variants={m:{k:f["methods"][m] for k,f in doc["fields"].items()} for m in METHODS}
        variants["ai02_numeric"]=classify([r["layer"] for r in rows],None,"numeric")["candidate"]
        if n in previous:
            variants["ai02_hybrid_saved"]=previous[n]["hybrid"]["candidate"]
        for i,(row,(text,k,_)) in enumerate(zip(rows,truth[n],strict=True),1):
            for m in METHODS:
                add(m,"rows",row[m]==text)
                if row[m]!=text:
                    reading.append(dict(id=n,line=i,field=k,method=m,expected=text,actual=row[m]))
        for method,got in variants.items():
            add(method,"documents",got==expected)
            for k,item in expected.items():
                ok=got[k]==item
                add(method,k,ok)
                add(method,"all",ok)
                add(method,"present" if item["evidence"] else "missing",ok)
                if item["status"]=="conflict":
                    add(method,"exact_conflict",ok)
                    add(method,"detected_conflict",got[k]["status"]=="conflict")
                if got[k]["status"]=="conflict":
                    add(method,"conflict_precision",item["status"]=="conflict")
                if not ok:
                    reason="baseline"
                    if method in METHODS:
                        reason="reading" if perfect[k]==item else "extraction_on_correct_text"
                    errors.append(dict(id=n,method=method,field=k,reason=reason,
                                       expected=item,actual=got[k]))
    return dict(counts=counts,states=dict(states),errors=errors,reading=reading)


def main():
    split,truth=load("split"),load("gold")
    old=load("../ai02/oracle")
    previous=load("../ai02/predictions")
    metadata=load("layers")
    docs=metadata["docs"]
    repeat=[n for n in docs if n in old]
    truth.update({n:[r[2:] for r in old[n]] for n in repeat})
    groups={group:[n for n,tag in split.items() if group in tag] for group in
            ("dev","check","mirror","ledger")}
    groups["repeat"]=repeat
    results={group:score(names,truth,previous) for group,names in groups.items()}
    for group,report in results.items():
        print(group,report["states"])
        for m,c in report["counts"].items():
            print(m,*(c.get(k) for k in ("rows","present","exact_conflict","documents")))
        print([(x["id"],x["field"],x["reason"]) for x in report["errors"] if x["method"]=="proposed"])
    save("metrics",results)
    pages=observations()
    run=load("runtime")
    names=groups["check"]
    stages={n:dict(prepare=docs[n]["prepare_s"],ocr=sum(
        pages[f"{n}_{p+1}.png"]["seconds"] for p in range(len(docs[n]["sizes"]))),
        extract=run["docs"][n]) for n in docs}
    avg=sum(sum(stages[n].values()) for n in names)/len(names)
    # Illustrative inputs only. No power meter, tariff data or staff observations.
    watts,tariff,hourly,minutes=40,8,600,3
    energy=avg/3600*watts/1000*tariff
    review=minutes/60*hourly
    costs={str(n):dict(machine_hours=n*avg/3600,editor_hours=n*minutes/60,
                       electricity_rub=n*energy,review_rub=n*review)
           for n in (1,100,1000,10000)}
    save("cost",dict(measured_s=stages,mean_check_stage_sum_s=avg,
                     assumptions=dict(watts=watts,rub_per_kwh=tariff,
                                      rub_per_editor_hour=hourly,minutes_per_doc=minutes),
                     scenario=costs))


if __name__=="__main__":
    main()
