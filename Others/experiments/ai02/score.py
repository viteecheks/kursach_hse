"""Only this stage combines predictions with synthetic ground truth."""
from collections import Counter
from pathlib import Path
from statistics import median

from common import fingerprint, read, texts, v1, write


def reference(rows):
    entries = [(k,val,i,s) for i,(_,_,s,k,val) in enumerate(rows,1) if k]
    candidate = v1.pack(entries)
    v1.validate(candidate,[r[2] for r in rows])
    return candidate


def mismatches(doc,rows):
    out = []
    for i,(actual,expected) in enumerate(zip(doc["rows"],rows,strict=True),1):
        page,row,s,k,_ = expected
        v1.require((page,row)==(actual["page"],actual["row"]))
        if actual["text"] != s:
            out.append(dict(line=i,page=page,row=row,field=k,expected=s,read=actual["text"]))
    return out


def measures(names,method,docs,refs,diffs,preds,cache):
    counts = {k:[0,0] for k in v1.FIELDS+[
        "all","present","missing","conflict","documents","clean_documents","clean_fields",
        "pdf_affected_fields","other_fields","conflict_detection","conflict_precision",
        "evidence_precision","evidence_recall"]}
    def add(k,value):
        counts[k][0] += int(value)
        counts[k][1] += 1
    errors, times, cpu, tokens = [],[],[],Counter()
    for name in names:
        record = preds[name][method]
        got = record["candidate"]
        if got is not None:
            v1.validate(got,texts(docs[name]))
        exp = refs[name]
        add("documents",got==exp)
        if not diffs[name]:
            add("clean_documents",got==exp)
        touched = {x["field"] for x in diffs[name]}
        for k,target in exp.items():
            result = got[k] if got else None
            ok = result==target
            add(k,ok)
            add("all",ok)
            add("missing" if target["status"]=="missing" else "present",ok)
            if not diffs[name]:
                add("clean_fields",ok)
            add("pdf_affected_fields" if k in touched else "other_fields",ok)
            actual_conflict = bool(result and result["status"]=="conflict")
            if target["status"]=="conflict":
                add("conflict",ok)
                add("conflict_detection",actual_conflict)
            if actual_conflict:
                add("conflict_precision",target["status"]=="conflict")
            evidence = result["evidence"] if result else []
            for item in evidence:
                add("evidence_precision",item in target["evidence"])
            for item in target["evidence"]:
                add("evidence_recall",item in evidence)
            if not ok:
                errors.append(dict(id=name,field=k,pdf_affected=k in touched,
                                   expected=target,actual=result))
        elapsed = record["wall_ns"]/1e6
        if method in ("dolphin","hybrid"):
            answer = cache["answers"][name]
            elapsed += answer["ms"]
            for key in ("prompt_tokens","completion_tokens","total_tokens"):
                tokens[key]+=answer["usage"][key]
        times.append(elapsed)
        cpu.append(record["cpu_ns"]/1e6)
    return dict(counts=counts,errors=errors,wall_ms=sum(times),median_ms=median(times),
                python_cpu_ms=sum(cpu),tokens=dict(tokens))


def main():
    docs, split, gold, preds = map(read,["inputs","split","oracle","predictions"])
    v1.require(docs.keys()==split.keys()==gold.keys()==preds.keys())
    cache = read("responses") if Path("responses.json").exists() else None
    if cache:
        v1.require(cache["inputs"]==fingerprint(docs))
    refs = {n:reference(rows) for n,rows in gold.items()}
    diffs = {n:mismatches(d,gold[n]) for n,d in docs.items()}
    report = dict(pdf_errors={n:v for n,v in diffs.items() if v},groups={})
    for group in ["dev","check"]+sorted({f for _,f in split.values()}):
        names = [n for n in docs if group in split[n]]
        metrics = {m:measures(names,m,docs,refs,diffs,preds,cache) for m in preds[names[0]]}
        report["groups"][group] = dict(documents=len(names),rows=sum(len(gold[n]) for n in names),
            pdf_ms=sum(docs[n]["read_ms"] for n in names),methods=metrics)
        if group in ("dev","check"):
            for m,values in metrics.items():
                print(group,m,values["counts"],round(values["wall_ms"],3))
        else:
            for values in metrics.values():
                del values["errors"]
    write("report",report)


if __name__=="__main__":
    main()
