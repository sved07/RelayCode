"""Additional loopback checks. Loaded only in an approved disposable project."""
import http.client
import http.server
import threading
import unittest


class Origin(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.calls+=1
        self.send_response(302 if self.path=="/redirect" else 200)
        if self.path=="/redirect":
            self.send_header("Location","/other")
        self.send_header("Content-Type","text/plain")
        self.end_headers()
        self.wfile.write(self.server.tag)
    def log_message(self,*args):pass


class Boundary(unittest.TestCase):
    def keep(self,server):
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    def origin(self,tag):
        server=http.server.ThreadingHTTPServer(("127.0.0.1",0),Origin)
        server.calls=0
        server.tag=tag
        threading.Thread(target=server.serve_forever,kwargs={"poll_interval":0.02},daemon=True).start()
        return self.keep(server)

    def proxy(self,origin):
        from proxy import start_proxy
        return self.keep(start_proxy("http://127.0.0.1:"+str(origin.server_port),2))

    def get(self,server,path):
        from contextlib import closing
        with closing(http.client.HTTPConnection("127.0.0.1",server.server_port,timeout=3)) as conn:
            conn.request("GET",path)
            r=conn.getresponse()
            return r.status,r.read()

    def test_separate_origins(self):
        a=self.proxy(self.origin(b"first"))
        b=self.proxy(self.origin(b"second"))
        self.assertEqual(self.get(a,"/item"),(200,b"first"))
        self.assertEqual(self.get(b,"/item"),(200,b"second"))

    def test_separate_caches(self):
        origin=self.origin(b"data")
        a,b=self.proxy(origin),self.proxy(origin)
        for server in (a,b,a,b):
            self.assertEqual(self.get(server,"/same"),(200,b"data"))
        self.assertEqual(origin.calls,2)

    def test_preserve_redirect(self):
        origin=self.origin(b"redirect")
        self.assertEqual(self.get(self.proxy(origin),"/redirect")[0],302)
        self.assertEqual(origin.calls,1)
