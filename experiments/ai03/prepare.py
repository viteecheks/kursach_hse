"""Extract the selectable layer and render the same pages for local OCR."""
import hashlib
import json
import resource
import time
from pathlib import Path

import pdfplumber
import pypdfium2 as pdfium


def prepare():
    old = json.loads(Path("../ai02/inputs.json").read_text())
    plans = json.loads(Path("plans.json").read_text())
    for n,d in old.items():
        if any(not r["text"] for r in d["rows"]):
            plans[n] = [{k:r[k] for k in ("page","row","box")} for r in d["rows"]]
    Path(".build/pages").mkdir(parents=True,exist_ok=True)
    result = {}
    for n,rows in plans.items():
        tick = time.perf_counter()
        path = Path("../ai02/pdf" if n.startswith("T") else "pdf")/(n+".pdf")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if n in old and digest!=old[n]["sha256"]:
            raise ValueError(n)
        with pdfplumber.open(path) as pdf, pdfium.PdfDocument(path) as raster:
            sizes = []
            for p,page in enumerate(pdf.pages,1):
                sizes.append([page.width,page.height])
                image = raster[p-1].render(scale=3).to_pil()
                image.save(f".build/pages/{n}_{p}.png")
                for row in rows:
                    if row["page"]==p:
                        row["layer"] = page.crop(row["box"]).extract_text().strip()
        result[n] = dict(sha256=digest,rows=rows,sizes=sizes,prepare_s=time.perf_counter()-tick)
    usage = resource.getrusage(resource.RUSAGE_SELF)
    Path("layers.json").write_text(json.dumps(dict(docs=result,cpu_s=usage.ru_utime+usage.ru_stime,
        peak_bytes=usage.ru_maxrss),ensure_ascii=False,indent=1)+"\n")


if __name__=="__main__":
    prepare()
