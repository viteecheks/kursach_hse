import copy
import hashlib
import json
import unittest
from pathlib import Path

from experiment import evaluate,read,expected
from tariff_review.core import analyze,compare,parse
from tariff_review.jobs import Queue,OPS,validate
from tariff_review.ocr import Replay,validated


class LocalGate:
    def allowed(self,source,ops,observed,now):
        return source=="fixture" and ops==OPS


class Review(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.inputs=read("inputs")
        cls.ocr=Replay("vision.json")

    def doc(self,name,mode="combined"):
        return analyze(name,self.inputs[name],self.ocr,mode)

    def test_split(self):
        split=read("split")
        self.assertEqual(len(split),54)
        dev={t["layout"] for t in split.values() if t["part"]=="dev"}
        check={t["layout"] for t in split.values() if t["part"]=="check"}
        self.assertFalse(dev & check)
        self.assertEqual(len({x["pdf_sha256"] for x in self.inputs.values()}),54)
        gold=read("gold")
        for n,t in split.items():
            self.assertEqual(t["conflict"],any(len(v)>1 for v in expected(gold[n]).values()))

    def test_replay(self):
        self.assertEqual(len(self.ocr.pages),252)
        for n,d in self.inputs.items():
            self.assertEqual(d["pdf_sha256"],hashlib.sha256(Path(f"pdf/{n}.pdf").read_bytes()).hexdigest())
            result=self.doc(n)
            self.assertEqual(result,read("vision/packages/"+n))
            validate(result,n,d["pdf_sha256"])

    def test_units_and_repeated_number(self):
        self.assertEqual(parse("* Бонус 0,75 п. п."),("bonus_bp",75))
        self.assertIsNone(parse("Бонус 0,75 п.л."))
        self.assertIsNone(parse("Бонус 0,75%"))
        self.assertEqual(parse("Ставка 0%"),("rate_bp",0))
        self.assertIsNone(parse("До 25% с учётом акций"))
        self.assertEqual(self.doc("Q34-1")["fields"]["bonus_bp"]["values"],[125])

    def test_genuine_ocr_error(self):
        item=self.doc("Q31-3","page_text")["fields"]["bonus_bp"]
        self.assertEqual(item["uncertain_lines"],[5])
        self.assertEqual(item["status"],"unreadable")
        combined=self.doc("Q31-3")["fields"]["bonus_bp"]
        self.assertEqual(combined["values"],[50,75])
        self.assertEqual(combined["status"],"conflict")

    def test_unreadable_distinct_from_removal(self):
        d=read("vision/diffs")
        field=lambda n,k:d[n]["changes"][k]["change"]
        self.assertEqual(field("Q22-2","new_only"),"unreadable")
        self.assertEqual(d["Q22-2"]["issues"][1][0]["cell"]["page"],2)
        self.assertEqual(field("Q21-2","new_only"),"disappeared")
        self.assertEqual(field("Q21-2","rate_bp"),"changed")
        self.assertEqual(field("Q23-2","subscription"),"appeared")
        self.assertEqual(len(d),36)
        self.assertRaises(ValueError,compare,self.doc("Q21-1"),self.doc("Q22-2"))

    def test_heldout_counts(self):
        split=read("split")
        stats=read("vision/metrics")
        for tag,conflict in (("clean",False),("conflict",True)):
            ids=[n for n,t in split.items() if t["part"]=="check" and t["conflict"]==conflict]
            pred={n:self.doc(n) for n in ids}
            self.assertEqual(evaluate(ids,pred,read("gold")),stats[tag]["combined"])
        self.assertEqual(stats["clean"]["combined"]["counts"]["false_conflict_docs"],[0,24])
        self.assertEqual(stats["conflict"]["combined"]["counts"]["conflict_recall"],[12,12])

    def test_bad_inputs(self):
        self.assertRaises(ValueError,self.ocr.read,"Q11-1_1_page.png","wrong")
        self.assertRaises(ValueError,validated,[dict(text="x",box=[0,0,2,1])])
        obj=self.doc("Q21-1")
        for k,v in [("schema","future"),("publishable",True),("requires_editor",False)]:
            self.assertRaises(ValueError,validate,dict(obj,**{k:v}),"Q21-1",obj["sha256"])
        obj["fields"]["rate_bp"]["status"]="conflict"
        self.assertRaises(ValueError,validate,obj,"Q21-1",obj["sha256"])

    def test_real_packages_in_queue(self):
        q=Queue(LocalGate(),lambda:1)
        self.addCleanup(q.db.close)
        for name,decision in [("Q21-1","confirmed"),("Q31-3","rejected"),("Q22-2","rejected")]:
            key=q.submit("fixture",name,Path("pdf",name+".pdf").read_bytes())
            self.assertEqual(q.run_one(lambda n,h:self.doc(n)),"review")
            token=q.inspect(key)["hash"]
            def decide(state):
                q.decide(key,token,"test-editor",state,"synthetic unit test",lambda _:True)
            if decision=="rejected":
                self.assertRaises(ValueError,decide,"confirmed")
            decide(decision)
            self.assertEqual(q.inspect(key)["state"],decision)
            self.assertFalse(q.inspect(key)["result"]["publishable"])


class Portable(unittest.TestCase):
    def test_tsv_adapter_synthetic_response_only(self):
        from unittest.mock import patch
        from tariff_review.ocr import Tesseract
        import struct
        data=b"x"*16+struct.pack(">II",200,100)
        tsv="level\tleft\ttop\twidth\theight\tconf\ttext\n5\t20\t20\t100\t25\t91\tВклад\n"
        with patch("pathlib.Path.read_bytes",return_value=data),patch("subprocess.run") as run:
            run.return_value.stdout=tsv.encode()
            arr=Tesseract(".").read("sample.png",hashlib.sha256(data).hexdigest())
            self.assertEqual(arr,[dict(box=[.1,.2,.6,.45],text="Вклад",confidence=.91)])
            self.assertEqual(run.call_args.kwargs["timeout"],60)

    def test_replay_prior_unit_error(self):
        # Archived OCR result is a regression case, never part of the new evaluation.
        original=json.loads(Path("../ai03/packages/N31-2.json").read_text())
        err=original["rows"][3]["vision"]
        self.assertTrue(err.endswith("п.л."))
        self.assertIsNone(parse(err))
