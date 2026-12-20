"""Opt-in only. Reuse the verified local backend from ai02, never start on import."""
import hashlib
import json
import secrets
import signal
import socket
import subprocess
import sys
import time

from .assistant import LABELS, PROMPT, Session, catalog
from .bench import ROOT, run, save


def stop(*args):
    raise SystemExit("interrupted")


def main(chat=False):
    sys.path.insert(0, str(ROOT.parent / "ai02"))
    from offline import EXPECTED, local
    for path, digest in EXPECTED.items():
        with path.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != digest:
                raise RuntimeError("hash mismatch")
    key = secrets.token_hex(24)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", local.PORT))
    calls = []

    def predict(q, prev):
        if server.poll() is not None:
            raise RuntimeError("server stopped")
        tick = time.perf_counter()
        schema = {"type": "string", "enum": LABELS}
        reply = local.request(key, dict(messages=[
            dict(role="system", content=PROMPT),
            dict(role="user", content=json.dumps([prev, q], ensure_ascii=False))],
            temperature=0, seed=42, max_tokens=12, cache_prompt=False,
            response_format={"type": "json_schema", "json_schema": {"name": "intent", "schema": schema}}))
        raw = reply["choices"][0]["message"]["content"]
        calls.append(dict(q=q, prev=prev, raw=raw, usage=reply["usage"],
                          ms=1000*(time.perf_counter()-tick)))
        if len(calls) % 20 == 0:
            print(len(calls), flush=True)
        try:
            return json.loads(raw)
        except ValueError:
            return None

    signal.signal(signal.SIGTERM, stop)
    start = time.perf_counter()
    server = subprocess.Popen([local.SERVER, "--offline", "--no-webui", "--host", "127.0.0.1",
                               "--port", str(local.PORT), "--api-key", key, "-m", local.MODEL,
                               "-c", "2048", "-np", "1"],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(240):
            if server.poll() is not None:
                raise RuntimeError("server unavailable")
            try:
                local.request(key)
                break
            except (ValueError, OSError):
                time.sleep(.25)
        else:
            raise TimeoutError()
        startup = time.perf_counter()-start
        if chat:
            from .guarded import chat as guarded_chat
            guarded_chat(predict)
            return
        rows = run("dolphin", predict)
    finally:
        server.terminate()
        try:
            server.wait(20)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait()
        print("stopped", server.returncode, flush=True)
    save("dolphin", rows, calls=calls, startup_s=startup, exit=server.returncode,
         hashes={p.name:h for p,h in EXPECTED.items()},
         files={p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in ROOT.glob("*.py")})


if __name__ == "__main__":
    if sys.argv[1:] not in (["--benchmark"], ["--chat"]):
        raise SystemExit("choose --benchmark or --chat")
    main(sys.argv[1] == "--chat")
