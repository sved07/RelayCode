import unittest
from unittest.mock import Mock,patch
from relaycode import gate43 as gate,batches,trials

class Gate(unittest.TestCase):
    def setUp(self):
        import contextlib, io
        output=contextlib.redirect_stdout(io.StringIO())
        output.__enter__()
        self.addCleanup(output.__exit__,None,None,None)
        self.src={"store.py":b"""class Store:
    def keep(self, data):
        for k,v in data:
            print(k,v)
    def changes(self, a, b):
        first=sorted(a)
        second=sorted(b)
        return first,second
"""}
        self.contract="keep accepts a dict[str,bytes]. changes returns ONE sorted list[str]."
        self.team=Mock()
        self.team.s=dict(contract41="store.py",case41="example")
        self.team.g=dict(jobs={"store.py":{}})
        self.bad=dict(valid=False,passed=1,failed=["bad"],details=["ValueError"])
        self.team.r.ask.return_value=None

    def test_no_inference(self):
        self.assertEqual(gate.adapters(self.src,""),{})

    def test_mapping_and_list(self):
        result=gate.adapters(self.src,self.contract)
        self.assertIn("data.items()",result["store.py"])
        self.assertIn("changes_groups",result["store.py"])
        compile(result["store.py"],"store.py","exec")
        self.assertFalse(gate.adapters({"store.py":result["store.py"].encode()},self.contract))

    def test_only_group_unpack(self):
        raw="from store import Store\nfirst,second=s.changes(a,b)\nassert s.changes(a,b)==[]"
        result=gate.adapters(dict(self.src,**{"test_x.py":raw.encode()}),self.contract)
        trials.check_assertions(raw,result["test_x.py"])
        self.assertEqual(result["test_x.py"].count("changes_groups"),1)

    def test_migration_declined(self):
        self.team.g.update(state="paused")
        self.src["test_x.py"]=b"from store import Store\nfirst,second=s.changes(a,b)"
        self.team.s["contract41"]=self.contract
        with patch.object(trials,"capture",return_value=self.src),patch.object(gate,"attempt") as trial:
            with self.assertRaisesRegex(ValueError,"declined"):gate.recover(self.team,lambda _:False)
            trial.assert_not_called()

    def test_failed_cached_result_still_blocks(self):
        with patch.object(trials,"capture",return_value=self.src),patch.object(gate.childcheck,"evidence",return_value=self.bad) as check:
            for _ in range(2):
                with self.assertRaisesRegex(ValueError,"No repair reply"):gate.enforce(self.team)
            self.assertEqual(check.call_count,1)
            self.assertEqual(self.team.g["gate43"]["calls"],0)

    def test_passing_cache_invalidated(self):
        with patch.object(trials,"capture",return_value=self.src),patch.object(gate.childcheck,"evidence",return_value=dict(valid=True)) as check:
            gate.enforce(self.team)
            gate.enforce(self.team)
            self.src["store.py"]+=b"# edit"
            gate.enforce(self.team)
            self.assertEqual(check.call_count,2)

    def test_repair_limit(self):
        with patch.object(trials,"capture",return_value=self.src),patch.object(gate.childcheck,"evidence",return_value=self.bad):
            self.team.r.ask.return_value="invalid ("
            for _ in range(2):
                with self.assertRaises(SyntaxError):gate.enforce(self.team)
            with self.assertRaisesRegex(ValueError,"Two unsuccessful"):gate.enforce(self.team)
            self.assertEqual(self.team.r.ask.call_count,2)

    def test_equal_only_when_opted_in(self):
        report=dict(count=0,ok=[],errors=[],skipped=[])
        self.assertTrue(trials.compare(report,report))
        self.assertFalse(trials.compare(report,report,True))
        self.assertTrue(trials.compare(dict(report,count=1,ok=["a"]),report,True))

    def test_multiple_classes_and_helpers(self):
        raw="""import unittest
import proxy
class Handler:
    pass
class A(unittest.TestCase):
    def check_it(self):
        self.assertTrue(proxy.start_proxy)
    def test_first(self):
        self.check_it()
class B(unittest.TestCase):
    def test_second(self):
        self.assertIsNotNone(proxy.start_proxy)
if __name__ == "__main__":
    unittest.main()
"""
        result=batches.merge(dict(total=8,names=[],source=""),"test_proxy.py",raw,False,["proxy.py"])
        self.assertEqual(len(result["names"]),2)
        self.assertNotIn("unittest.main",result["source"])
        with self.assertRaisesRegex(ValueError,"Conflicting helper"):
            batches.merge(result,"test_proxy.py",raw.replace("pass","x=3"),False,["proxy.py"])

    def test_scripted_repair_before_first_generated_test(self):
        import tempfile
        from pathlib import Path
        from relaycode import benchmark
        from relaycode.__main__ import Agent
        from relaycode.swarm import Swarm
        from relaycode.project import Project,digest
        from relaycode.router import Router
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/"suite"
            root.mkdir()
            path=root/"scheduler.py"
            path.write_text('def run_tasks(tasks, workers):\n    return []\n')
            p=Project(root,Path(d)/"home")
            try:
                router=Router({})
                router.ask=Mock(return_value="""from concurrent.futures import ThreadPoolExecutor
def run_tasks(tasks, workers):
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(lambda task: task(), tasks))
""")
                t=Swarm(Agent(p,router,lambda _:True))
                t.a.policy="none"
                t.s.update(case41="scheduler",contract41=benchmark.contract("scheduler"),
                           written=[path.name],mode="code",step=1,task="scheduler")
                t.g=dict(task="scheduler",jobs={path.name:dict(done=digest(path.read_text())),"test_tasks.py":{}})
                self.assertTrue(gate.enforce(t))
                self.assertFalse(gate.enforce(t))
                self.assertTrue(t.g["gate43"]["result"]["valid"])
                router.ask.assert_called_once()
                self.assertFalse((root/"test_tasks.py").exists())
            finally:p.db.close()
