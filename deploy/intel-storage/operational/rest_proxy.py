#!/usr/bin/env python3
"""Loopback front for the local REST service, so clients that build <url>/rest/v1/<path> work unchanged.

rest_proxy.py <port> <unix socket of the REST service>. Binds 127.0.0.1 only. The request path is checked and decoded once by
local_guard.resolve(); anything ambiguous is refused (400) and only the canonical path is forwarded. It drops the apikey header
(hosted-gateway concept); authorisation is the signed token, checked by the REST service. Nothing is logged.
"""
import http.client
import socket
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from local_guard import Refused, resolve

PREFIX = "/rest/v1"
HOP = {"connection", "keep-alive", "transfer-encoding", "host", "apikey", "content-length", "server", "date"}


class Upstream(http.client.HTTPConnection):
    def __init__(self, path):
        super().__init__("localhost", timeout=60)
        self.path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.path)


def handler(sock_path):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def forward(self):
            length = int(self.headers.get("content-length") or 0)
            body = self.rfile.read(length) if length else None
            try:
                kind, _, canonical, query = resolve(self.path)
            except Refused as exc:
                self.send_error(exc.status)
                return
            if kind == "other":
                self.send_error(404)
                return
            target = canonical[len(PREFIX):] + (f"?{query}" if query else "")
            upstream = Upstream(sock_path)
            try:
                upstream.request(self.command, target, body=body,
                                 headers={k: v for k, v in self.headers.items() if k.lower() not in HOP})
                response = upstream.getresponse()
                data = response.read()
            except OSError:
                self.send_error(503)
                return
            finally:
                upstream.close()
            self.send_response(response.status, response.reason)
            for key, value in response.getheaders():
                if key.lower() not in HOP:
                    self.send_header(key, value)
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(data)

        do_GET = do_HEAD = do_POST = do_PATCH = do_PUT = do_DELETE = forward

    return Handler


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), handler(sys.argv[2])).serve_forever()
