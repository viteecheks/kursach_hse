"""Explicitly opt-in local benchmark. No downloads, no remote endpoints."""
import hashlib
import resource
import secrets
import signal
import subprocess
import time

from common import fingerprint, local, read, texts, write

EXPECTED = {
    local.SERVER:"48847b69eca8cc5a5cb331e1d6376f2d7263c8d7bdc8cd052e14a61fcedf3503",
    local.MODEL:"4c001f29d4edbd9327a6df8e16e2b7907a64e0e31b0a7abe9c779a96773f304e",
}


def stop(*args):
    raise SystemExit("interrupted")


def run():
    docs = read("inputs")
    for path,expected in EXPECTED.items():
        with path.open("rb") as source:
            if hashlib.file_digest(source,"sha256").hexdigest()!=expected:
                raise RuntimeError("unexpected binary or model")
    key = secrets.token_hex(24)
    start = time.perf_counter()
    output = dict(inputs=fingerprint(docs),model=local.MODEL.name,
                  hashes={p.name:h for p,h in EXPECTED.items()},answers={})
    signal.signal(signal.SIGTERM,stop)
    server = subprocess.Popen([local.SERVER,"--offline","--no-webui","--host","127.0.0.1",
                               "--port",str(local.PORT),"--api-key",key,"-m",local.MODEL,
                               "-c","2048","-np","1"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        for _ in range(240):
            if server.poll() is not None:
                raise RuntimeError("server unavailable")
            try:
                local.request(key)
                break
            except (OSError,ValueError):
                time.sleep(.25)
        else:
            raise TimeoutError()
        output["startup_s"] = time.perf_counter()-start
        for i,(name,doc) in enumerate(docs.items(),1):
            if server.poll() is not None:
                raise RuntimeError("server stopped")
            tick = time.perf_counter()
            reply = local.predict(key,texts(doc))
            output["answers"][name] = dict(ms=1000*(time.perf_counter()-tick),
                raw=reply["choices"][0]["message"]["content"],usage=reply["usage"])
            if i%10 == 0:
                print(i,round(time.perf_counter()-start,2),flush=True)
    finally:
        server.terminate()
        try:
            server.wait(20)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait()
        usage = resource.getrusage(resource.RUSAGE_CHILDREN)
        output.update(wall_s=time.perf_counter()-start,server_cpu_s=usage.ru_utime+usage.ru_stime,
                      server_peak_rss_bytes_macos=usage.ru_maxrss,exit_code=server.returncode)
        write("responses" if len(output["answers"])==len(docs) else "incomplete",output)
        print("stopped",server.returncode,len(output["answers"]),flush=True)


if __name__ == "__main__":
    run()
