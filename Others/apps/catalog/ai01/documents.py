"""Чтение только ограниченных синтетических документов и ответов ИИ 01."""
import json
import unicodedata
from functools import lru_cache
from hashlib import sha256
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError

from . import protocol

MAX_FILE = 32768
ROOT = settings.BASE_DIR / "experiments" / "ai01"
RESPONSES = "5125750355df38c4461180c913d0fba1cededb4b88bb81bc5b53c1518730646f"


def unique_keys(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate keys")
    return obj


def decode(text):
    try:
        return json.loads(text, object_pairs_hook=unique_keys)
    except (ValueError, RecursionError) as exc:
        raise ValidationError("Нужен корректный JSON без повторяющихся ключей.") from exc


def read_upload(upload, *, result=False):
    suffix = Path(upload.name).suffix.lower()
    if suffix not in ((".json",) if result else (".txt", ".json")):
        raise ValidationError("Допустим TXT или JSON, для результата только JSON.")
    if not 0 < upload.size <= MAX_FILE:
        raise ValidationError("Файл должен быть непустым и не больше 32 КиБ.")
    try:
        text = upload.read(MAX_FILE + 1).decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValidationError("Сохраните файл в UTF-8.") from exc
    if result:
        return decode(text)
    if suffix == ".json":
        lines = decode(text)
    else:
        lines = text.replace("\r\n", "\n").removesuffix("\n").split("\n")
    validate_lines(lines)
    return lines


def validate_lines(lines):
    if type(lines) is not list or not 1 <= len(lines) <= 80:
        raise ValidationError("Ожидается массив из 1–80 строк одного документа.")
    for line in lines:
        if (type(line) is not str or not line.strip() or len(line) > 320
                or any(unicodedata.category(c)[0] == "C" or c in "\u2028\u2029" for c in line)):
            raise ValidationError("Нужны непустые строки до 320 символов без управляющих знаков.")


def document_hash(lines):
    return sha256("\n".join(lines).encode("utf-8")).hexdigest()


@lru_cache(maxsize=1)
def inputs():
    files = [(ROOT / name).read_bytes() for name in ("dev.json", "check.json", "prompt.txt")]
    docs = json.loads(files[0]) | json.loads(files[1])
    return {tuple(lines): key for key, lines in docs.items()}, sha256(b"".join(files)).hexdigest()


def known_document(lines):
    try:
        return tuple(lines) in inputs()[0]
    except OSError:
        return False


@lru_cache(maxsize=1)
def corpus():
    # Никаких импортов исполняемого кода из experiments или путей из запроса.
    docs, digest = inputs()
    data = (ROOT / "responses.json").read_bytes()
    if sha256(data).hexdigest() != RESPONSES:
        return {}
    cached = json.loads(data)
    if digest != cached["inputs"]:
        return {}
    return {lines: (key, cached["answers"][key]["raw"]) for lines, key in docs.items()}


def cached_reply(lines):
    if not known_document(lines):
        return None
    try:
        match = corpus().get(tuple(lines))
    except OSError:
        return None
    if match is None:
        return None
    key, raw = match
    labels = json.loads(raw)
    model, rejected = protocol.extract(lines, labels)
    return {"origin": f"Dolphin · ИИ 01 · {key}", "candidate": model, "rejected": rejected}


def imported_reply(lines, data):
    if (type(data) is not dict or set(data) != {"document_sha256", "candidate"}
            or data["document_sha256"] != document_hash(lines)):
        raise ValidationError("Нужны document_sha256 этого документа и candidate ИИ 01.")
    candidate = data["candidate"]
    try:
        protocol.validate(candidate, lines)
        for item in candidate.values():
            if [e["line"] for e in item["evidence"]] != sorted(e["line"] for e in item["evidence"]):
                raise ValueError
    except (ValueError, TypeError, KeyError) as exc:
        raise ValidationError("Неверная схема ИИ 01, номер строки, цитата или значение.") from exc
    return {"origin": "Импорт JSON · авторство модели не проверено",
            "candidate": candidate, "rejected": []}
