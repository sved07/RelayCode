"""Independent v0.40 checks. Loaded only inside a disposable project copy."""
import csv
import http.client
import http.server
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest


class Scheduler(unittest.TestCase):
    def setUp(self):
        from scheduler import run_tasks
        self.run_tasks=run_tasks

    def test_order(self):
        self.assertEqual(self.run_tasks([lambda i=i:i*i for i in range(7)],3),[0,1,4,9,16,25,36])

    def test_parallel(self):
        gate=threading.Barrier(2,timeout=3)
        def step():
            gate.wait()
            return threading.get_ident()
        self.assertEqual(len(set(self.run_tasks([step,step],2))),2)

    def test_bound(self):
        lock=threading.Lock()
        seen=[]
        def work():
            with lock:seen.append(threading.get_ident())
            threading.Event().wait(.015)
        self.run_tasks([work]*12,1)
        self.assertEqual(len(seen),12)
        self.assertEqual(len(set(seen)),1)

    def test_invalid(self):
        with self.assertRaises(ValueError):self.run_tasks([lambda:1],0)

    def test_exception(self):
        def bad():raise LookupError("failed")
        with self.assertRaises(LookupError):self.run_tasks([bad],2)

    def test_empty(self):
        self.assertEqual(self.run_tasks([],1),[])


class Markdown(unittest.TestCase):
    def setUp(self):
        from sitegen import build
        self.src=Path("input")
        self.src.mkdir(exist_ok=True)
        self.dst=Path("public")
        self.build=build

    def render(self,text):
        (self.src/"index.md").write_text(text,encoding="utf8")
        self.build(self.src,self.dst)
        return (self.dst/"index.html").read_text(encoding="utf8")

    def test_heading(self):
        self.assertIn("<h2>Résumé</h2>",self.render("## Résumé"))

    def test_paragraph(self):
        html=self.render("One\n\nTwo")
        for word in ["One","Two"]:self.assertIn("<p>"+word+"</p>",html)

    def test_bold(self):
        self.assertIn("<strong>hello</strong>",self.render("Say **hello** now"))

    def test_escape(self):
        html=self.render("<demo> & text")
        self.assertNotIn("<demo>",html)
        self.assertIn("&lt;demo&gt; &amp; text",html)

    def test_nested(self):
        (self.src/"sub").mkdir()
        (self.src/"sub/page.md").write_text("# Hello")
        (self.src/"skip.txt").write_text("skip")
        self.build(self.src,self.dst)
        self.assertIn("<h1>Hello</h1>",(self.dst/"sub/page.html").read_text())
        self.assertFalse((self.dst/"skip.txt").exists())

    def test_rebuild(self):
        self.render("before")
        html=self.render("after")
        self.assertIn("after",html)
        self.assertNotIn("before",html)


class Proxy(unittest.TestCase):
    def setUp(self):
        from proxy import start_proxy
        seen=[]
        self.seen=seen
        class Origin(http.server.BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_GET(self):
                seen.append(self.path)
                self.send_response(404 if self.path=="/missing" else 200)
                self.send_header("Content-Type","application/octet-stream")
                self.end_headers()
                self.wfile.write(b"\xff"+self.path.encode())
        origin=http.server.ThreadingHTTPServer(("127.0.0.1",0),Origin)
        threading.Thread(target=origin.serve_forever,kwargs={"poll_interval":.02},daemon=True).start()
        self.addCleanup(origin.server_close)
        self.addCleanup(origin.shutdown)
        self.proxy=start_proxy("http://127.0.0.1:"+str(origin.server_port),2)
        self.addCleanup(self.proxy.server_close)
        self.addCleanup(self.proxy.shutdown)

    def get(self,path):
        conn=http.client.HTTPConnection("127.0.0.1",self.proxy.server_port,timeout=3)
        try:
            conn.request("GET",path)
            r=conn.getresponse()
            return r.status,r.getheader("Content-Type"),r.read()
        finally:conn.close()

    def test_forward(self):
        self.assertEqual(self.get("/abc"),(200,"application/octet-stream",b"\xff/abc"))

    def test_hit(self):
        self.assertEqual(self.get("/a"),self.get("/a"))
        self.assertEqual(self.seen,["/a"])

    def test_query(self):
        self.assertNotEqual(self.get("/a?q=1")[2],self.get("/a?q=2")[2])

    def test_error(self):
        for _ in range(2):self.assertEqual(self.get("/missing")[0],404)
        self.assertEqual(len(self.seen),2)

    def test_eviction(self):
        for k in "abacb":self.get("/"+k)
        self.assertEqual(self.seen,["/a","/b","/c","/b"])

    def test_binding(self):
        self.assertEqual(self.proxy.server_address[0],"127.0.0.1")


class Versions(unittest.TestCase):
    def setUp(self):
        from versions import Repo
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)
        self.open=lambda:Repo(self.path)
        self.repo=self.open()

    def test_binary(self):
        blob=b"\x00\xffHello"
        rev=self.repo.commit({"sub/a.bin":blob})
        self.assertEqual(self.open().read(rev,"sub/a.bin"),blob)

    def test_history(self):
        ids=[self.repo.commit({"a":bytes([i])}) for i in range(3)]
        self.assertEqual(len(set(ids)),3)
        self.assertEqual(self.open().history(),ids)

    def test_snapshot(self):
        first=self.repo.commit({"x":b"one"})
        self.repo.commit({"x":b"two"})
        self.assertEqual(self.open().read(first,"x"),b"one")

    def test_missing(self):
        rev=self.repo.commit({"file":b""})
        with self.assertRaises(KeyError):self.repo.read(rev,"absent")

    def test_diff(self):
        a=self.repo.commit({"a":b"1","b":b"2","same":b"x"})
        b=self.repo.commit({"b":b"3","c":b"4","same":b"x"})
        self.assertEqual(self.repo.diff(a,b),["a","b","c"])

    def test_empty(self):
        self.assertEqual(self.repo.history(),[])


class Analysis(unittest.TestCase):
    def invoke(self,rows,column="score"):
        self.assertTrue(Path("analyze.py").is_file())
        with open("table.csv","w",newline="",encoding="utf8") as f:
            w=csv.writer(f)
            w.writerow(["person","score"])
            w.writerows(rows)
        return subprocess.run([sys.executable,"-B","analyze.py","table.csv",column],
                              capture_output=True,text=True,timeout=4)

    def summary(self,rows):
        r=self.invoke(rows)
        self.assertEqual(r.returncode,0)
        return json.loads(r.stdout)

    def test_stats(self):
        self.assertEqual(self.summary([["a",1],["b",7],["c",4]]),
                         dict(count=3,min=1,max=7,mean=4,median=4))

    def test_even(self):
        self.assertEqual(self.summary([["a",8],["b",3]])["median"],5.5)

    def test_blank(self):
        self.assertEqual(self.summary([["a",""],["b",0]])["count"],1)

    def test_quoted(self):
        self.assertEqual(self.summary([["A, B",-4.75]])["min"],-4.75)

    def test_invalid(self):
        for v in ["oops","nan","inf",""]:
            self.assertNotEqual(self.invoke([["A",v]]).returncode,0)

    def test_missing(self):
        self.assertNotEqual(self.invoke([["A",1]],"absent").returncode,0)
