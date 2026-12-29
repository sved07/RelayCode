"""Source shared by offline fixtures executed in standalone subprocesses."""

LOOPBACK = """
import socketserver
from http.server import HTTPServer, ThreadingHTTPServer

class NumericBind:
    def server_bind(self):
        # HTTPServer normally calls getfqdn here. These local fixtures only
        # need the numeric address and port assigned by the operating system.
        if self.server_address[0] != "127.0.0.1":
            raise ValueError("Expected IPv4 loopback")
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

class LocalHTTPServer(NumericBind, HTTPServer):
    pass

class LocalThreadingHTTPServer(NumericBind, ThreadingHTTPServer):
    pass

"""
