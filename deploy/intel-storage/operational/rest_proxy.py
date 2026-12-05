#!/usr/bin/env python3
"""Loopback front for the local REST service, so clients that build <url>/rest/v1/<path> work unchanged. Local names only.

rest_proxy.py <port> <unix socket of the REST service> <local_names.txt>. Binds 127.0.0.1 only. Fail closed: the request is checked
and decoded once by local_guard.route(); only a local table or function name is forwarded, and only its canonical path. Anything
else is refused: 404 for a name that is not local (no hosted route exists on the front), 400 for an ambiguous or malformed request,
405 for an unsupported method. It drops the apikey header (hosted-gateway concept); authorisation is the signed token, checked by
the REST service. Nothing is logged.
"""
import http.client
import socket
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from local_guard import Refused, refuses_note_write, resolve, route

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


def handler(sock_path, local_names):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def refuse(self, status):
            self.close_connection = True
            self.send_response(status)
            self.send_header("connection", "close")
            self.send_header("content-length", "0")
            self.end_headers()

        def send_error(self, code, message=None, explain=None):
            self.refuse(405 if code == 501 else 400)

        def forward(self):
            if self.headers.get("transfer-encoding"):
                return self.refuse(400)
            try:
                length = int(self.headers.get("content-length") or 0)
                if length < 0:
                    raise ValueError("negative length")
                _, target = route(self.path, self.command, local_names)
            except ValueError:
                return self.refuse(400)
            except Refused as exc:
                return self.refuse(exc.status)
            body = self.rfile.read(length) if length else None
            if refuses_note_write(resolve(self.path)[1], self.command, body, self.headers.get("prefer", "")):
                return self.refuse(403)
            upstream = Upstream(sock_path)
            try:
                upstream.request(self.command, target[len(PREFIX):], body=body,
                                 headers={k: v for k, v in self.headers.items() if k.lower() not in HOP})
                response = upstream.getresponse()
                data = response.read()
            except OSError:
                return self.refuse(503)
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

        def refuse_method(self):
            self.refuse(405)

        do_GET = do_HEAD = do_POST = do_PATCH = do_DELETE = forward
        do_PUT = do_OPTIONS = do_TRACE = do_CONNECT = refuse_method

    return Handler


if __name__ == "__main__":
    names = frozenset(Path(sys.argv[3]).read_text().split())
    ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), handler(sys.argv[2], names)).serve_forever()
