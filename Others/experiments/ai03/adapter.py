"""Read-only bridge to the CURRENT catalog form and adapter. Does not save."""
import json
from datetime import date

from pipeline import VERSION, load, observations, package, save, sha, v1


def projection(obj):
    if obj.get("schema")!=VERSION or obj.get("publishable") is not False:
        raise ValueError("unsupported or unsafe package")
    n=obj["id"]
    docs=load("layers")["docs"]
    if n not in docs:
        raise ValueError("unknown document")
    expected=package(n,docs[n],observations())
    canonical=lambda data:json.dumps(data,sort_keys=True,allow_nan=False)
    if canonical(obj)!=canonical(expected):
        raise ValueError("package differs from local source and recognition")
    lines=[r["proposed"] for r in obj["rows"]]
    if any(not s.strip() for s in lines):
        raise ValueError("unreadable cell cannot be dropped")
    candidate={k:f["methods"]["proposed"] for k,f in obj["fields"].items()}
    v1.validate(candidate,lines)
    return lines,dict(document_sha256=sha("\n".join(lines).encode()),candidate=candidate)


def inspect_upload(lines,result):
    from django.core.files.uploadedfile import SimpleUploadedFile
    from apps.catalog.ai01.forms import DocumentForm, comparison
    from apps.catalog.ai01.adapter import AI01, envelope
    from apps.catalog.ai01.documents import imported_reply
    def upload(name,obj):
        return SimpleUploadedFile(name,json.dumps(obj,ensure_ascii=False).encode(),"application/json")
    form=DocumentForm(files={"document":upload("lines.json",lines),"result":upload("result.json",result)})
    # Exercise upload cleaners only. No source registry, product lookup, save or DB.
    form.cleaned_data={"source":object(),"synthetic":True,**form.files}
    restored=form.clean_document()
    form.cleaned_data["document"]=restored
    checked=form.clean_result()
    imported_reply(restored,checked)
    raw=envelope("synthetic",restored,date(2027,1,1),date(2027,2,1),checked)
    adapter=AI01()
    candidate=adapter.normalize(raw)
    adapter.validate(candidate,raw)
    issues=candidate.evidence["issues"]
    if not issues or candidate.terms["rules"] is not None:
        raise ValueError("unexpectedly eligible for calculation")
    return dict(fields=len(list(comparison(candidate.evidence))),issues=issues)


def setup():
    import os
    import sys
    from pathlib import Path
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
    os.environ["DJANGO_SETTINGS_MODULE"]="config.settings"
    import django
    django.setup()


if __name__=="__main__":
    setup()
    result={}
    for n in load("layers")["docs"]:
        obj=load("packages/"+n)
        if any(not r["proposed"] for r in obj["rows"]):
            result[n]=dict(blocked="unreadable")
            continue
        args=projection(obj)
        result[n]=inspect_upload(*args)
        if n in ("T204","N33-2"):
            save(f"examples/{n}.lines",args[0])
            save(f"examples/{n}.result",args[1])
    save("compatibility",result)
