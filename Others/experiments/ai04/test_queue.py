import copy
import hashlib
import json
import subprocess
import sys
import unittest
from pathlib import Path

from tariff_review.jobs import OPS, Queue, Retryable
from tariff_review.core import build


class Rights:
    def __init__(self):
        self.grants={"A":set(OPS),"B":set(OPS)}
    def allowed(self,source,ops,observed,now):
        return ops<=self.grants.get(source,set())


def fixture(name,sha):
    rows=[]
    for i,text in enumerate(["Вклад","Ставка 9%","Срок 90 дней"],1):
        rows.append(dict(row=i,page=1,box=[0,i,10,i+1],line=i,layer=text,page_text=text,strip_text=text))
    return build(name,sha,"fixture","combined",rows)


class QueueTests(unittest.TestCase):
    def setUp(self):
        self.now=400
        self.rights=Rights()
        self.q=Queue(self.rights,lambda:self.now)
        self.key=self.q.submit("A","X",b"synthetic")
        self.addCleanup(self.q.db.close)

    def test_idempotency_and_revision(self):
        self.assertEqual(self.key,self.q.submit("A","X",b"synthetic"))
        self.assertNotEqual(self.key,self.q.submit("A","X",b"changed"))
        self.assertNotEqual(self.key,self.q.submit("B","X",b"synthetic"))
        self.assertEqual(self.q.db.execute("SELECT count(*) FROM jobs").fetchone()[0],3)

    def test_retry_success(self):
        def transient(*_):
            raise Retryable()
        self.assertEqual(self.q.run_one(transient),"retry")
        self.now+=1
        self.assertIsNone(self.q.run_one(fixture))
        self.now+=1
        self.assertEqual(self.q.run_one(fixture),"review")
        self.assertEqual(self.q.inspect(self.key)["attempts"],2)
        self.assertEqual(self.key,self.q.submit("A","X",b"synthetic"))
        self.assertIsNone(self.q.run_one(fixture))

    def test_stop_after_three(self):
        def transient(*_):
            raise Retryable()
        for delay,state in [(2,"retry"),(4,"retry"),(5,"stopped")]:
            self.assertEqual(self.q.run_one(transient),state)
            self.now+=delay
        self.assertIsNone(self.q.run_one(fixture))
        self.assertEqual(self.q.inspect(self.key)["attempts"],3)

    def test_invalid_citation_is_terminal(self):
        def tampered(*args):
            out=fixture(*args)
            out["fields"]["rate_bp"]["evidence"][0]["quote"]="Ставка 90%"
            return out
        self.assertEqual(self.q.run_one(tampered),"stopped")
        self.assertIsNone(self.q.inspect(self.key)["result"])

    def test_revoke_while_queued(self):
        self.rights.grants["A"].remove("local")
        self.assertRaises(PermissionError,self.q.submit,"A","X",b"synthetic")
        self.assertEqual(self.q.run_one(fixture),"revoked")
        self.assertRaises(PermissionError,self.q.inspect,self.key)

    def test_revoke_during_processing(self):
        def revoke(*args):
            self.rights.grants["A"].remove("result")
            return fixture(*args)
        self.assertEqual(self.q.run_one(revoke),"revoked")
        self.assertIsNone(self.q._job(self.key)["output"])

    def test_revoke_after_review_preserves_inventory(self):
        self.q.run_one(fixture)
        other=self.q.submit("B","X",b"synthetic")
        self.rights.grants["A"].clear()
        self.q.revoke("A")
        self.assertRaises(PermissionError,self.q.inspect,self.key)
        self.assertIsNotNone(self.q._job(self.key)["output"])
        self.assertEqual(self.q.inspect(other)["state"],"queued")
        self.rights.grants["A"]=set(OPS)
        self.assertRaises(PermissionError,self.q.inspect,self.key)

    def test_stale_worker(self):
        def delayed(*args):
            self.now+=121
            self.assertEqual(self.q.run_one(fixture),"review")
            return fixture(*args)
        self.assertEqual(self.q.run_one(delayed),"stale")
        self.assertEqual(self.q.inspect(self.key)["attempts"],2)

    def test_manual_only(self):
        self.q.run_one(fixture)
        job=self.q.inspect(self.key)
        self.assertEqual(job["state"],"review")
        def decide(actor,token):
            self.q.decide(self.key,token,actor,"confirmed","checked",lambda a:a=="test-editor")
        self.assertRaises(PermissionError,decide,"visitor",job["hash"])
        self.assertRaises(ValueError,decide,"test-editor","wrong")
        decide("test-editor",job["hash"])
        self.assertRaises(ValueError,decide,"test-editor",job["hash"])
        self.assertFalse(self.q.inspect(self.key)["result"]["publishable"])

    def test_no_decision_after_revocation(self):
        self.q.run_one(fixture)
        job=self.q.inspect(self.key)
        self.rights.grants["A"].remove("editor")
        self.assertRaises(PermissionError,self.q.decide,self.key,job["hash"],
                          "test-editor","confirmed","checked",lambda _:True)

    def test_missing_grant(self):
        self.assertRaises(PermissionError,self.q.submit,"unknown","X",b"synthetic")

    def test_django_registry(self):
        p=subprocess.run([sys.executable,"-B","isolated_django.py"],check=True,capture_output=True)
        self.assertIn(b"OK: isolated SQLite",p.stdout)
