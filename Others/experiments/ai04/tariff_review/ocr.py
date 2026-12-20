"""OCR boundary. Both implementations return normalized top-left rectangles."""
import csv
import hashlib
import io
import json
import math
import struct
import subprocess
import time
from pathlib import Path
from typing import Protocol


class OCR(Protocol):
    name: str
    def read(self,image:str,digest:str)->list[dict]: ...


def validated(rows):
    for item in rows:
        a,b,c,d=item["box"]
        if not (0<=a<c<=1 and 0<=b<d<=1 and isinstance(item["text"],str)):
            raise ValueError("invalid OCR observation")
    return rows


class Replay:
    def __init__(self,path):
        obj=json.loads(Path(path).read_text())
        self.name=obj["provider"]
        self.pages=obj["pages"]

    def read(self,image,digest):
        entry=self.pages[image]
        if entry["sha256"]!=digest:
            raise ValueError("wrong OCR input")
        return validated(entry["rows"])


class Tesseract:
    """Optional local executable with preinstalled Russian language data."""
    name="tesseract-rus-psm6"
    def __init__(self,folder):
        self.folder=Path(folder)

    def read(self,image,digest):
        if Path(image).name!=image:
            raise ValueError("image basename required")
        png=(self.folder/image).read_bytes()
        if hashlib.sha256(png).hexdigest()!=digest:
            raise ValueError("changed PNG")
        width,height=struct.unpack(">II",png[16:24])
        result=subprocess.run(["tesseract","stdin","stdout","-l","rus","--psm","6","tsv"],
                              input=png,capture_output=True,check=True,timeout=60)
        rows=[]
        for t in csv.DictReader(io.StringIO(result.stdout.decode()),delimiter="\t",quoting=csv.QUOTE_NONE):
            if t["level"]!="5" or not t["text"].strip():
                continue
            x,y,w,h=(int(t[k]) for k in ("left","top","width","height"))
            rows.append(dict(text=t["text"],box=[x/width,y/height,(x+w)/width,(y+h)/height],
                             confidence=float(t["conf"])/100))
        return validated(rows)


def assemble(name,doc,ocr):
    result=[]
    pages={}
    for i,r in enumerate(doc["rows"],1):
        row=dict(r,line=i)
        for mode in ("page","strip"):
            image=f"{name}_{r['page']}_{mode}.png"
            if image not in pages:
                pages[image]=ocr.read(image,doc["images"][image])
            if mode=="page":
                l,t,u,b=r["box"]
                bounds=(l/700,t/440,u/700,b/440)
            else:
                height=240*sum(x["page"]==r["page"] for x in doc["rows"])+60
                top=30+(r["row"]-1)*240
                bounds=(0,top/height,1,(top+225)/height)
            l,t,u,b=bounds
            parts=[]
            for o in pages[image]:
                x,y,z,w=o["box"]
                if l<=(x+z)/2<u and t<=(y+w)/2<b:
                    parts.append(o)
            row[mode+"_text"]=" ".join(x["text"] for x in sorted(parts,key=lambda p:p["box"][0])).strip()
        result.append(row)
    return result
