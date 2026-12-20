"""Create an offline comparison kit in .build. Includes exactly the PNGs used by Vision."""
from pathlib import Path
from zipfile import ZipFile,ZIP_DEFLATED
import hashlib
import json


def build(out):
    docs=json.loads(Path("inputs.json").read_text())
    images={n:h for d in docs.values() for n,h in d["images"].items()}
    files=[Path(".build/images")/n for n in images]
    for path in files:
        if hashlib.sha256(path.read_bytes()).hexdigest()!=images[path.name]:
            raise ValueError("image hash")
    files.extend(Path("pdf").glob("*.pdf"))
    files.extend(Path("tariff_review").glob("*.py"))
    files.extend(Path(n) for n in ("inputs.json","split.json","gold.json","vision.json",
        "vision/metrics.json","vision/times.json","capture.py","experiment.py","compare_ocr.py","LINUX.md"))
    with ZipFile(out,"w",compression=ZIP_DEFLATED) as archive:
        for path in sorted(files):
            archive.write(path,path.as_posix())


if __name__=="__main__":
    build(".build/ai04-portable.zip")
