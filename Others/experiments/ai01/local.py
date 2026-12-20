"""Offline inference with the existing LM Studio binaries."""
import hashlib
import http.client
import json
import secrets
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
HOME = Path.home() / ".lmstudio"
SERVER = HOME / "extensions/backends/llama.cpp-mac-arm64-apple-metal-advsimd-2.86.0/llama-server"
MODEL = HOME / "models/dphn/Dolphin3.0-Llama3.1-8B-GGUF/Dolphin3.0-Llama3.1-8B-Q4_K_M.gguf"
PROMPT = (ROOT / "prompt.txt").read_text()
LABELS = [s.split()[0] for s in PROMPT.splitlines() if " = " in s]
PORT = 49183


def request(key, payload=None):
    conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=120)
    try:
        conn.request("POST" if payload else "GET", "/v1/chat/completions" if payload else "/health",
                     json.dumps(payload) if payload else None,
                     {"Authorization": "Bearer " + key, "Content-Type": "application/json"})
        response = conn.getresponse()
        data = json.load(response)
        if response.status != 200:
            raise ValueError(data)
        return data
    finally:
        conn.close()


def predict(key, lines):
    schema = {"type": "array", "minItems": len(lines), "maxItems": len(lines),
              "items": {"type": "string", "enum": LABELS}}
    return request(key, dict(messages=[
        dict(role="system", content=PROMPT),
        dict(role="user", content=json.dumps(lines, ensure_ascii=False))],
        temperature=0, seed=42, max_tokens=128, cache_prompt=False,
        response_format={"type": "json_schema", "json_schema": {"name": "labels", "schema": schema}}))


def fingerprint():
    return hashlib.sha256(b''.join((ROOT / f).read_bytes() for f in
                                   ("dev.json", "check.json", "prompt.txt"))).hexdigest()


def run():
    key = secrets.token_hex(24)
    output = dict(model=MODEL.name, backend=SERVER.parent.name, inputs=fingerprint(), answers={})
    with MODEL.open("rb") as f:
        output["sha256"] = hashlib.file_digest(f, "sha256").hexdigest()
    proc = subprocess.Popen([SERVER, "--offline", "--no-webui", "--host", "127.0.0.1",
                             "--port", str(PORT), "--api-key", key, "-m", MODEL,
                             "-c", "2048", "-np", "1"])
    try:
        for _ in range(240):
            if proc.poll() is not None:
                raise RuntimeError("server exited")
            try:
                request(key)
                break
            except (OSError, ValueError):
                time.sleep(.25)
        else:
            raise TimeoutError()
        for split in ("dev", "check"):
            for name, lines in json.loads((ROOT / (split + ".json")).read_text()).items():
                reply = predict(key, lines)
                answer = reply["choices"][0]["message"]["content"]
                print(name, answer, flush=True)
                output["answers"][name] = dict(raw=answer, usage=reply["usage"])
        (ROOT / "responses.json").write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n")
    finally:
        proc.terminate()
        proc.wait(timeout=30)


if __name__ == "__main__":
    run()
