"""Layout-specific reader. No access to annotations."""
import hashlib
import json
import time
from pathlib import Path

import pdfplumber


def parse(path):
    start = time.perf_counter()
    rows = []
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            head = next(w for w in page.extract_words() if w["text"] == "Текущая")
            x = 30 if head["x0"] < 300 else 300
            bands = sorted(r["top"] for r in page.rects if r["x0"] == x and r["height"] == 45)
            for i,y in enumerate(bands,1):
                bounds = [x,y,x+269,y+45]
                text = page.crop(bounds).extract_text().strip()
                rows.append(dict(page=page.page_number,row=i,box=bounds,text=text))
    return dict(rows=rows, sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                read_ms=(time.perf_counter()-start)*1000)


if __name__ == "__main__":
    docs = {p.stem:parse(p) for p in sorted(Path("pdf").glob("*.pdf"))}
    Path("inputs.json").write_text(json.dumps(docs,ensure_ascii=False,indent=1)+"\n")
    print(len(docs),sum(not r["text"] for d in docs.values() for r in d["rows"]))
