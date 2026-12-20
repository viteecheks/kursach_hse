"""Isolated SQLite queue. One synchronous worker, no publishing or deletion."""
import hashlib
import json
import sqlite3
from typing import Protocol

from . import VERSION
from .core import FIELDS

OPS=frozenset({"upload","local","editor","raw","evidence","archive","import_result","result"})


class Gate(Protocol):
    def allowed(self,source:str,ops:frozenset,observed:int,now:int)->bool: ...


class Retryable(Exception):
    pass


def digest(obj):
    return hashlib.sha256(json.dumps(obj,sort_keys=True,allow_nan=False).encode()).hexdigest()


def validate(result,name,sha):
    if (result["schema"]!=VERSION or result["synthetic"] is not True
            or result["publishable"] is not False or result["requires_editor"] is not True
            or result["document"]!=name or result["sha256"]!=sha
            or set(result["fields"])!=set(FIELDS)):
        raise ValueError("invalid result")
    for field in result["fields"].values():
        for ev in field["evidence"]:
            i=ev["line"]
            if type(i)!=int or not 1<=i<=len(result["rows"]):
                raise ValueError("bad line")
            row=result["rows"][i-1]
            if (ev["origin"] not in ("layer","page_text","strip_text")
                or ev["quote"]!=row[ev["origin"]] or any(ev[k]!=row[k] for k in ("page","row","box"))):
                raise ValueError("invalid citation")
    from .core import build,parse
    if result["method"]!="combined" or digest(build(name,sha,result["provider"],"combined",result["rows"]))!=digest(result):
        raise ValueError("inconsistent result")
    for key,f in result["fields"].items():
        if any(parse(e["quote"])!=(key,e["value"]) for e in f["evidence"]):
            raise ValueError("unsupported value")
        if sorted(set(e["value"] for e in f["evidence"]))!=f["values"]:
            raise ValueError("value mismatch")


class Queue:
    def __init__(self,gate,clock,path=":memory:"):
        self.gate,self.clock=gate,clock
        self.db=sqlite3.connect(path)
        self.db.row_factory=sqlite3.Row
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS jobs(
            id TEXT PRIMARY KEY,source TEXT,doc TEXT,sha TEXT,observed INTEGER,
            state TEXT,attempts INTEGER,due INTEGER,lease INTEGER,output TEXT,
            output_hash TEXT,decision TEXT);
        CREATE TABLE IF NOT EXISTS events(job TEXT,at INTEGER,event TEXT);
        """)

    def _event(self,key,event):
        self.db.execute("INSERT INTO events VALUES(?,?,?)",(key,self.clock(),event))

    def _job(self,key):
        r=self.db.execute("SELECT * FROM jobs WHERE id=?",(key,)).fetchone()
        if r is None:
            raise KeyError(key)
        return r

    def _allowed(self,r):
        return self.gate.allowed(r["source"],OPS,r["observed"],self.clock())

    def submit(self,source,doc,pdf):
        now=self.clock()
        if not self.gate.allowed(source,OPS,now,now):
            raise PermissionError()
        sha=hashlib.sha256(pdf).hexdigest()
        key=digest([VERSION,source,doc,sha])
        with self.db:
            cur=self.db.execute("INSERT OR IGNORE INTO jobs VALUES(?,?,?,?,?,'queued',0,0,0,NULL,NULL,NULL)",
                                (key,source,doc,sha,now))
            if cur.rowcount:
                self._event(key,"queued")
            elif not self._allowed(self._job(key)):
                raise PermissionError()
        return key

    def _state(self,key,state):
        self.db.execute("UPDATE jobs SET state=? WHERE id=?",(state,key))
        self._event(key,state)

    def run_one(self,worker):
        now=self.clock()
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            r=self.db.execute("""SELECT * FROM jobs WHERE
                (state IN ('queued','retry') AND due<=?) OR
                (state='running' AND lease<=?) ORDER BY rowid LIMIT 1""",(now,now)).fetchone()
            if not r:
                return None
            key=r["id"]
            if not self._allowed(r):
                self._state(key,"revoked")
                return "revoked"
            attempt=r["attempts"]+1
            if attempt>3:
                self._state(key,"stopped")
                return "stopped"
            self.db.execute("UPDATE jobs SET attempts=?,lease=? WHERE id=?",(attempt,now+120,key))
            self._state(key,"running")
        try:
            output=worker(r["doc"],r["sha"])
            validate(output,r["doc"],r["sha"])
            serialized=json.dumps(output,ensure_ascii=False,allow_nan=False)
            state="review"
        except Retryable:
            state="retry" if attempt<3 else "stopped"
        except Exception:
            state="stopped"
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            current=self._job(key)
            if current["state"]!="running" or current["attempts"]!=attempt:
                return "stale"
            if not self._allowed(current):
                state="revoked"
            if state=="review":
                self.db.execute("UPDATE jobs SET output=?,output_hash=? WHERE id=?",
                                (serialized,digest(output),key))
            if state=="retry":
                self.db.execute("UPDATE jobs SET due=? WHERE id=?",(self.clock()+2**attempt,key))
            self._state(key,state)
        return state

    def revoke(self,source):
        # Notification after the registry closes access. No erasure.
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            for r in self.db.execute("SELECT * FROM jobs WHERE source=? AND state!='revoked'",(source,)).fetchall():
                if not self._allowed(r):
                    self._state(r["id"],"revoked")

    def inspect(self,key):
        r=self._job(key)
        if r["state"]=="revoked" or not self._allowed(r):
            raise PermissionError()
        if r["output"] and digest(json.loads(r["output"]))!=r["output_hash"]:
            raise ValueError("stored result changed")
        return dict(state=r["state"],attempts=r["attempts"],sha=r["sha"],hash=r["output_hash"],
                    result=json.loads(r["output"]) if r["output"] else None)

    def decide(self,key,expected,actor,decision,reason,can_review):
        if not can_review(actor) or not actor or not reason.strip() or decision not in ("confirmed","rejected"):
            raise PermissionError()
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            job=self.inspect(key)
            if job["state"]!="review" or job["hash"]!=expected:
                raise ValueError("stale decision")
            obj=job["result"]
            flds=obj["fields"]
            mandatory=["product","rate_bp"]+(["days"] if flds["product"]["values"]==["deposit"] else ["balance"])
            if decision=="confirmed" and (obj["issues"] or any(not flds[k]["values"] for k in mandatory) or any(
                    f["status"] in ("review","unreadable","conflict") for f in obj["fields"].values())):
                raise ValueError("resolve issues in a new revision")
            self.db.execute("UPDATE jobs SET decision=? WHERE id=?",
                            (json.dumps([actor,decision,reason,expected]),key))
            self._state(key,decision)
