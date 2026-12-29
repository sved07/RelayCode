import io,json,os,tempfile,unittest
from contextlib import redirect_stdout
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from relaycode import benchmark as b
from relaycode.router import BIG
from relaycode.__main__ import Agent

class Bench(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home=Path(tmp.name)
        self.root=self.home/"suite"
        self.args=SimpleNamespace(directory=str(self.root),benchmark="scheduler",bench_check=False,approvals="none",groq_free=True)
        ctx=patch.dict(os.environ,{"HOME":str(self.home),"GROQ_API_KEY":"mock","HF_TOKEN":"","OPENROUTER_API_KEY":""})
        ctx.start()
        self.addCleanup(ctx.stop)
        self.log=io.StringIO()
        out=redirect_stdout(self.log)
        out.__enter__()
        self.addCleanup(out.__exit__,None,None,None)

    def launch(self):
        b.main(self.args,Agent,lambda _:True)
        return json.loads((self.root/"relay-results.json").read_text())

    def test_parallel_counts(self):
        meter=b.Meter(self.home,"parallel",lambda *_:dict(usage=dict(total_tokens=200)))
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(lambda _:meter("provider",{}),range(40)))
        with self.assertRaises(b.quota.Exhausted):meter("provider",{})
        self.assertEqual(b.Meter(self.home,"parallel").totals(),(40,40,8000))

    def test_token_stop(self):
        meter=b.Meter(self.home,"test",lambda *_:dict(usage=dict(total_tokens=60001)))
        meter("provider",{})
        with self.assertRaises(b.quota.Exhausted):meter("provider",{})

    def test_incomplete(self):
        def fail(*args):raise OSError("offline")
        meter=b.Meter(self.home,"test",fail)
        with self.assertRaises(OSError):meter("provider",{})
        self.assertEqual(meter.totals(),(1,0,0))

    def test_foreign(self):
        self.root.mkdir()
        (self.root/"original").write_text("important")
        with self.assertRaises(ValueError):self.launch()

    def test_unknowns(self):
        row=dict(state="complete",unchanged=True,readme=True,review_issues=0,tests=dict(valid=True),
                 acceptance=dict(valid=True),requests=40,attempts=40,measured=40,tokens=60000)
        self.assertTrue(b.eligible(row))
        for key,value in dict(measured=39,requests=41,tokens=60001,tests={},unchanged=False,review_issues=1).items():
            self.assertFalse(b.eligible({**row,key:value}))

    def test_unavailable(self):
        with patch.object(b,"request",return_value=dict(data=[])):
            self.assertEqual(self.launch()["projects"]["scheduler"]["state"],"unavailable")
            self.assertEqual(self.launch()["automated_passes"],0)

    def test_broken(self):
        data=b.check("scheduler",{"scheduler.py":b"def run_tasks(tasks,workers):return []"})
        self.assertFalse(data["acceptance"]["valid"])
        self.assertFalse(data["tests"]["valid"])

    def test_scheduled(self):
        src="""from concurrent.futures import ThreadPoolExecutor
def run_tasks(tasks,workers):
    with ThreadPoolExecutor(workers) as pool:
        return list(pool.map(lambda f:f(),tasks))
"""
        tests="""import unittest
from scheduler import run_tasks
class Test(unittest.TestCase):
    def test_empty(self):self.assertEqual(run_tasks([],1),[])
    def test_order(self):self.assertEqual(run_tasks([lambda:3,lambda:7],2),[3,7])
    def test_invalid(self):self.assertRaises(ValueError,run_tasks,[],0)
    def test_strings(self):self.assertEqual(run_tasks([lambda:"hey"],1),["hey"])
    def test_raises(self):self.assertRaises(ZeroDivisionError,run_tasks,[lambda:1/0],1)
    def test_false(self):self.assertIs(run_tasks([lambda:False],2)[0],False)
    def test_many(self):self.assertEqual(len(run_tasks([lambda:None]*10,3)),10)
    def test_sum(self):self.assertEqual(sum(run_tasks([lambda:2]*3,2)),6)
"""
        files={"scheduler.py":src,"test_scheduler.py":tests,"README.md":"# Scheduler\n\nUsage\n\n    python3 -m unittest -v\n"}
        plan=dict(contract="scheduler.run_tasks(tasks, workers) runs concurrent tasks.",jobs=[
            dict(path=k,role=r,goal="Implement "+k,needs=[] if i==0 else ["scheduler.py"])
            for i,(k,r) in enumerate(zip(files,["developer","tester","writer"]))])
        def transport(p,body=None):
            if body is None:return dict(data=[dict(id=BIG)])
            payload=json.loads(body["messages"][-1]["content"])
            content=files[payload["path"]] if "path" in payload else json.dumps(plan)
            return dict(choices=[dict(message=dict(content=content))],usage=dict(total_tokens=123))
        with patch.object(b,"request",transport):
            result=self.launch()
        row=result["projects"]["scheduler"]
        self.assertEqual(row["state"],"complete",self.log.getvalue()[-900:])
        self.assertEqual(row["requests"],4)
        self.assertEqual(row["tokens"],492)
        self.assertEqual(result["automated_passes"],1,row)
        self.args.bench_check=True
        with patch.object(b,"request",side_effect=AssertionError):
            self.assertEqual(self.launch()["automated_passes"],1)
            (self.root/"scheduler"/"scheduler.py").write_text("pass")
            self.assertEqual(self.launch()["automated_passes"],0)
