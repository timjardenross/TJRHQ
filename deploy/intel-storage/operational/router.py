#!/usr/bin/env python3
"""Loopback router: intelligence tables to the local REST service, everything else to hosted, unchanged.

router.py <port>. Environment: ROUTER_LOCAL_SOCKET (PostgREST unix socket), ROUTER_JWT_SECRET_FILE (local signing secret, read
only), ROUTER_HOSTED_URL (hosted REST base, used for non-local names only), ROUTER_TABLES (file of local table, view and function
names). Binds 127.0.0.1 only. Nothing is logged.

Local names: the path is checked and decoded once (local_guard.route). The caller must present a local service token from
mint_token.py (intel_app or intel_read); the hosted service key is refused for local names, and it is never sent to the local
service. The caller's own token is forwarded unchanged, so the router never widens a role; a read token cannot write.
Non-local names go to hosted with the caller's headers exactly as before. If the local service is down the answer is 503:
there is no fallback from one store to the other.
"""
import http.client
import os
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from local_guard import Refused, bearer, refuses_write, route, verify_local_token
from rest_proxy import HOP, PREFIX, Upstream


def settings(env) -> dict:
    return {
        "socket": env["ROUTER_LOCAL_SOCKET"],
        "secret": Path(env["ROUTER_JWT_SECRET_FILE"]).read_bytes().strip(),
        "hosted": urllib.parse.urlsplit(env["ROUTER_HOSTED_URL"]),
        "tables": frozenset(Path(env["ROUTER_TABLES"]).read_text().split()),
    }


def handler(cfg):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def refuse(self, status):
            self.send_response(status)
            self.send_header("content-length", "0")
            self.end_headers()

        def forward(self):
            length = int(self.headers.get("content-length") or 0)
            body = self.rfile.read(length) if length else None
            try:
                decision, target = route(self.path, cfg["tables"])
            except Refused as exc:
                return self.refuse(exc.status)
            if decision == "local":
                role = verify_local_token(bearer(self.headers.get("authorization")), cfg["secret"])
                if role is None:
                    return self.refuse(401)
                if refuses_write(role, self.command):
                    return self.refuse(403)
                headers = {k: v for k, v in self.headers.items() if k.lower() not in HOP}
                upstream, path = Upstream(cfg["socket"]), target[len(PREFIX):]
            else:
                hosted = cfg["hosted"]
                kind = http.client.HTTPSConnection if hosted.scheme == "https" else http.client.HTTPConnection
                upstream, path = kind(hosted.hostname, hosted.port, timeout=60), target
                headers = {k: v for k, v in self.headers.items() if k.lower() not in {"connection", "host", "content-length", "transfer-encoding"}}
                headers["Host"] = hosted.netloc
            try:
                upstream.request(self.command, path, body=body, headers=headers)
                response = upstream.getresponse()
                data = response.read()
            except (OSError, http.client.HTTPException):
                return self.refuse(503)          # never fall back from one store to the other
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
    ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), handler(settings(os.environ))).serve_forever()
