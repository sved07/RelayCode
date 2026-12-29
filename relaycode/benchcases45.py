"""Scored in disposable subprocesses after generation. No credential access required."""
import ast
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
from http.client import HTTPConnection
from pathlib import Path
import tempfile
import unittest


class Jobs(unittest.TestCase):
    def setUp(self):
        from jobqueue import Queue
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.open=lambda:Queue(Path(tmp.name)/"jobs.sqlite")
        self.q=self.open()

    def test_empty(self):
        self.assertIsNone(self.q.claim())

    def test_order(self):
        ids=[self.q.enqueue(x) for x in ("","π","π")]
        self.assertEqual(len(set(ids)),3)
        self.assertTrue(all(type(x) is int and x>0 for x in ids))
        self.assertEqual([self.q.claim() for _ in ids],list(zip(ids,["","π","π"])))

    def test_ack(self):
        i=self.q.enqueue("a")
        self.q.claim()
        self.q.ack(i)
        self.assertIsNone(self.open().claim())
        with self.assertRaises(KeyError):self.q.retry(i)

    def test_retry(self):
        a,b=[self.q.enqueue(x) for x in "ab"]
        self.q.claim()
        self.q.retry(a)
        self.assertEqual([self.q.claim(),self.q.claim()],[(b,"b"),(a,"a")])

    def test_restart(self):
        i=self.q.enqueue("stored")
        self.assertEqual(self.open().claim(),(i,"stored"))
        self.assertIsNone(self.open().claim())
        self.open().retry(i)
        self.assertEqual(self.q.claim(),(i,"stored"))

    def test_invalid(self):
        i=self.q.enqueue("ready")
        for f in (self.q.ack,self.q.retry):
            for n in (i,i+100):
                with self.assertRaises(KeyError):f(n)
        self.assertEqual(self.q.claim(),(i,"ready"))

    def test_shared(self):
        ids=[self.q.enqueue(str(i)) for i in range(12)]
        with ThreadPoolExecutor(6) as pool:
            rows=list(pool.map(lambda _:self.q.claim(),range(18)))
        self.assertCountEqual(rows,[(x,str(i)) for i,x in enumerate(ids)]+[None]*6)

    def test_multiple_handles(self):
        i=self.q.enqueue("one")
        with ThreadPoolExecutor(4) as pool:
            rows=list(pool.map(lambda _:self.open().claim(),range(4)))
        self.assertCountEqual(rows,[(i,"one"),None,None,None])


class Expr(unittest.TestCase):
    def setUp(self):
        from expression import evaluate
        self.run_expr=evaluate

    def test_priority(self):
        self.assertEqual(self.run_expr(" 7 + 3 * (10 - 8) "),13)

    def test_assoc(self):
        self.assertEqual(self.run_expr("16/4/2-2-1"),-1)
        self.assertEqual(self.run_expr("3/2"),1.5)

    def test_power(self):
        self.assertEqual(self.run_expr("2**3**2"),512)

    def test_sign(self):
        for text,value in [("-2**2",-4),("2**-2",0.25),("--5 + +4",9),("(-2)**2",4)]:
            self.assertEqual(self.run_expr(text),value)

    def test_nesting(self):
        self.assertEqual(self.run_expr(" ( ( 4 - (2+3) ) * -6 ) "),6)

    def test_zero(self):
        with self.assertRaises(ZeroDivisionError):self.run_expr("1/(5-5)")

    def test_invalid(self):
        for text in ["","2 3","1+","((4)","3)","()","x","abs(2)","3.4","2//2","2(4)"]:
            with self.assertRaises(ValueError):self.run_expr(text)

    def test_static_rules(self):
        for p in Path.cwd().rglob("*.py"):
            if p.name.startswith(("test_","_relay_")):continue
            tree=ast.parse(p.read_bytes())
            forbidden={"eval","exec","compile"}
            for node in ast.walk(tree):
                if isinstance(node,ast.ImportFrom) and node.module=="builtins":
                    forbidden.update(alias.asname or alias.name for alias in node.names if alias.name in forbidden)
            for n in ast.walk(tree):
                if isinstance(n,ast.Call):
                    if isinstance(n.func,ast.Name):self.assertNotIn(n.func.id,forbidden)
                    if isinstance(n.func,ast.Attribute) and n.func.attr in ("eval","exec","compile"):
                        # Permit regular-expression construction, not dynamic execution.
                        modules={a.asname or a.name for i in tree.body if isinstance(i,ast.Import) for a in i.names if a.name=="re"}
                        self.assertTrue(n.func.attr=="compile" and ast.unparse(n.func.value) in modules)
                if isinstance(n,ast.ImportFrom):self.assertNotEqual(n.module,"ast")
                if isinstance(n,ast.Import):self.assertNotIn("ast",[a.name for a in n.names])


class Sync(unittest.TestCase):
    def setUp(self):
        from filesync import sync
        self.sync=sync
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.src,self.dst=self.root/"src",self.root/"dst"
        self.src.mkdir()
        (self.src/"a").write_bytes(b"new")

    def test_recursive(self):
        (self.src/"Z").mkdir()
        (self.src/"Z"/"π").write_bytes(bytes(range(256)))
        self.assertEqual(self.sync(self.src,self.dst),["Z/π","a"])
        self.assertEqual((self.dst/"Z"/"π").read_bytes(),bytes(range(256)))

    def test_repeat(self):
        self.sync(self.src,self.dst)
        self.assertEqual(self.sync(self.src,self.dst),[])

    def test_change(self):
        import os
        self.dst.mkdir()
        p=self.dst/"a"
        p.write_bytes(b"old")
        m=(self.src/"a").stat().st_mtime_ns
        os.utime(p,ns=(m,m))
        self.assertEqual(self.sync(self.src,self.dst),["a"])
        self.assertEqual(p.read_bytes(),b"new")

    def test_preserve(self):
        self.dst.mkdir()
        (self.dst/"extra").write_bytes(b"keep")
        self.sync(self.src,self.dst)
        self.assertEqual((self.dst/"extra").read_bytes(),b"keep")

    def test_overlap(self):
        for a,b in [(self.src,self.src),(self.src,self.src/"nested"),(self.src,self.root)]:
            with self.assertRaises(ValueError):self.sync(a,b)

    def test_source_link(self):
        (self.src/"z").symlink_to(self.src/"a")
        with self.assertRaises(ValueError):self.sync(self.src,self.dst)
        self.assertFalse((self.dst/"a").exists())

    def test_dest_link(self):
        self.dst.mkdir()
        sentinel=self.root/"sentinel"
        sentinel.write_bytes(b"safe")
        (self.dst/"a").symlink_to(sentinel)
        with self.assertRaises(ValueError):self.sync(self.src,self.dst)
        self.assertEqual(sentinel.read_bytes(),b"safe")

    def test_conflict(self):
        (self.src/"z").write_bytes(b"x")
        (self.dst/"z").mkdir(parents=True)
        with self.assertRaises(ValueError):self.sync(self.src,self.dst)
        self.assertFalse((self.dst/"a").exists())


class Limiter(unittest.TestCase):
    def setUp(self):
        from limiter import start_server
        self.start=start_server
        self.now=4.0

    def server(self,n=2,seconds=5):
        s=self.start(n,seconds,lambda:self.now)
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        self.assertEqual(s.server_address[0],"127.0.0.1")
        return s

    def status(self,s,key="a",path="/"):
        with closing(HTTPConnection("127.0.0.1",s.server_port,timeout=4)) as c:
            c.request("GET",path,headers={} if key is None else {"X-Client":key})
            return c.getresponse().status

    def test_quota(self):
        s=self.server()
        self.assertEqual([self.status(s) for _ in range(4)],[200,200,429,429])

    def test_window(self):
        s=self.server(1)
        self.assertEqual(self.status(s),200)
        self.now=4.999
        self.assertEqual(self.status(s),429)
        self.now=5
        self.assertEqual(self.status(s),200)

    def test_clients(self):
        s=self.server(1)
        self.assertEqual([self.status(s,k) for k in "abba"],[200,200,429,429])

    def test_instances(self):
        a,b=self.server(1),self.server(1)
        self.assertEqual([self.status(s) for s in (a,b,a,b)],[200,200,429,429])

    def test_missing(self):
        s=self.server(1)
        for k in [None,"","   "]:self.assertEqual(self.status(s,k),400)
        self.assertEqual(self.status(s),200)

    def test_route(self):
        s=self.server(1)
        self.assertEqual(self.status(s,path="/other"),404)
        self.assertEqual(self.status(s),200)

    def test_atomic(self):
        s=self.server(3)
        with ThreadPoolExecutor(5) as pool:
            self.assertCountEqual(list(pool.map(lambda _:self.status(s),range(10))),[200]*3+[429]*7)

    def test_invalid(self):
        for n,t in [(0,1),(-1,1),(1,0),(1,-1)]:
            with self.assertRaises(ValueError):self.server(n,t)


class Resolve(unittest.TestCase):
    def setUp(self):
        from resolver import resolve
        self.solve=resolve

    def test_empty(self):
        self.assertEqual(self.solve({"a":{1:{}}},{}),{})

    def test_range(self):
        self.assertEqual(self.solve({"a":{1:{},2:{},4:{}}},{"a":(1,3)}),{"a":2})

    def test_transitive(self):
        c={"a":{1:{"b":(1,1)}},"b":{1:{"c":(1,3)}},"c":{2:{}},"u":{9:{}}}
        self.assertEqual(self.solve(c,{"a":(1,1)}),{"a":1,"b":1,"c":2})

    def test_backtrack(self):
        c={"a":{2:{"z":(2,2)},1:{"z":(1,1)}},"b":{1:{"z":(1,1)}},"z":{1:{},2:{}}}
        self.assertEqual(self.solve(c,{"a":(1,2),"b":(1,1)}),{"a":1,"b":1,"z":1})

    def test_cycle(self):
        c={"a":{1:{"b":(1,1)}},"b":{1:{"a":(1,1)}}}
        with self.assertRaises(ValueError):self.solve(c,{"a":(1,1)})

    def test_alternatives(self):
        c={"a":{3:{"a":(1,3)},2:{"missing":(1,2)},1:{}}}
        self.assertEqual(self.solve(c,{"a":(1,3)}),{"a":1})

    def test_missing(self):
        for c in [{},{"a":{3:{}}}]:
            with self.assertRaises(ValueError):self.solve(c,{"a":(1,2)})

    def test_priority_and_purity(self):
        c={"a":{1:{},2:{}},"z":{2:{"a":(1,1)},1:{"a":(2,2)}}}
        r={"z":(1,2),"a":(1,2)}
        original=deepcopy((c,r))
        self.assertEqual(self.solve(c,r),{"a":2,"z":1})
        self.assertEqual((c,r),original)
