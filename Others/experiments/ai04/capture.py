"""Bind OCR records to the exact PNGs. Does not consult truth or split."""
import argparse
import hashlib
import json
import time
from pathlib import Path
from tariff_review.ocr import Tesseract, validated


def capture(engine):
    docs=json.loads(Path("inputs.json").read_text())
    expected={img:d for doc in docs.values() for img,d in doc["images"].items()}
    folder=Path(".build/images")
    if engine=="vision":
        records=[json.loads(l) for l in Path(".build/vision.jsonl").read_text().splitlines()]
        pages={r["image"]:r for r in records}
        if len(records)!=len(expected) or pages.keys()!=expected.keys():
            raise ValueError("incomplete OCR run")
        provider="apple-vision-accurate-ru-en"
    else:
        ocr=Tesseract(folder)
        pages={}
        provider=ocr.name
    for img,digest in expected.items():
        if hashlib.sha256((folder/img).read_bytes()).hexdigest()!=digest:
            raise ValueError("input changed")
        if engine=="tesseract":
            start=time.perf_counter()
            rows=ocr.read(img,digest)
            pages[img]=dict(image=img,rows=rows,seconds=time.perf_counter()-start)
        validated(pages[img]["rows"])
        pages[img]["sha256"]=digest
    Path(engine+".json").write_text(json.dumps(dict(provider=provider,pages=pages),ensure_ascii=False)+"\n")


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("engine",choices=["vision","tesseract"])
    capture(cli.parse_args().engine)
