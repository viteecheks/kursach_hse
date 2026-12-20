import hashlib
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ai01"))
import evaluate as v1
import local


def read(key):
    return json.loads(Path(key+".json").read_text())


def write(key, obj):
    file = Path(key+".tmp")
    file.write_text(json.dumps(obj,ensure_ascii=False,indent=1)+"\n")
    file.replace(key+".json")


def texts(doc):
    return [r["text"] for r in doc["rows"]]


def fingerprint(docs):
    payload = {n:[d["sha256"],texts(d)] for n,d in docs.items()}
    return hashlib.sha256((local.PROMPT+json.dumps(payload,sort_keys=True)).encode()).hexdigest()
