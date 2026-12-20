"""Render portable OCR inputs and preserve the text layer independently."""
import hashlib
import json
from pathlib import Path

import pdfplumber
import pypdfium2 as pdfium
from PIL import Image, ImageOps


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def render():
    paths=Path(".build/images")
    paths.mkdir(exist_ok=True,parents=True)
    inputs={}
    for name,rows in json.loads(Path("plan.json").read_text()).items():
        path=Path("pdf")/(name+".pdf")
        pages={}
        with pdfplumber.open(path) as pdf,pdfium.PdfDocument(path) as raster:
            for p,page in enumerate(pdf.pages,1):
                orig=raster[p-1].render(scale=3).to_pil().convert("RGB")
                section=[r for r in rows if r["page"]==p]
                strip=Image.new("L",(1500,240*len(section)+60),255)
                for r in section:
                    box=r["box"]
                    r["layer"]=page.crop(box).extract_text().strip()
                    cut=orig.crop(tuple(3*i for i in box)).convert("L")
                    strip.paste(ImageOps.autocontrast(cut).resize((1395,225)),(45,30+(r["row"]-1)*240))
                for label,im in (("page",orig),("strip",strip)):
                    out=paths/f"{name}_{p}_{label}.png"
                    im.save(out)
                    pages[out.name]=digest(out)
        inputs[name]=dict(rows=rows,pdf_sha256=digest(path),images=pages)
    Path("inputs.json").write_text(json.dumps(inputs,ensure_ascii=False,indent=1)+"\n")


if __name__=="__main__":
    render()
