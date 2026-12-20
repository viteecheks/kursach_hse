"""Rebuild inside ai02, compare PDF hashes, text, order and coordinates."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from common import read, v1
from layout import parse

root = Path(__file__).resolve().parent
with tempfile.TemporaryDirectory(dir=root) as tmp:
    for script in ("corpus","read_pdf"):
        subprocess.run([sys.executable,root/(script+".py")],cwd=tmp,check=True)
    for name in ("split","oracle","inputs"):
        original = read(name)
        rebuilt = read(str(Path(tmp)/name))
        if name=="inputs":
            for records in (original,rebuilt):
                for doc in records.values():
                    doc.pop("read_ms")
        v1.require(original==rebuilt)
        print(name,"matches")
for name,result in read("layout_report").items():
    v1.require(parse(root/"layout"/(name+".pdf"))==result["rows"])
print("paired layout matches")
