#!/usr/bin/env python3
"""Loopback router, fail closed. Each request goes to exactly one place or is refused.

router.py <port>. Environment: ROUTER_LOCAL_SOCKET (PostgREST unix socket), ROUTER_JWT_SECRET_FILE (local signing secret, read
only), ROUTER_HOSTED_URL (hosted REST base, used only for the permitted list), ROUTER_TABLES (file of local table, view and
function names, local_names.txt), ROUTER_HOSTED_ROUTES (the explicit hosted pass-through list, hosted_routes.txt). Binds 127.0.0.1
only. Nothing is logged. Startup fails if any variable is missing or the two lists overlap.

Decision (local_guard.route): a local /rest/v1 name is served by the local REST service and needs a local service token from
mint_token.py (intel_app or intel_read). The hosted service key is refused for local names and never sent to the local service.
A read token cannot write (403). A canonical path on the hosted_routes list goes to hosted with the caller's headers, as before.
Everything else is refused: 404 for an unknown or unlisted route, 400 for an ambiguous or malformed request, 405 for an
unsupported method, 401 for a missing or bad local token. There is no fallback from one store to the other: if the local service
is down the answer is 503, and an unknown name is never sent to hosted.
"""
import http.client
import os
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from local_guard import (
    Refused,
    authorise_local,
    load_caller_scopes,
    load_hosted_routes,
    resolve,
    route,
)
from rest_proxy import HOP, PREFIX, Upstream


def settings(env) -> dict:
    local_names = frozenset(Path(env["ROUTER_TABLES"]).read_text().split())
    scopes_path = Path(env.get("ROUTER_CALLER_SCOPES", "/etc/tjrhq-local-rest/caller-scopes.json"))
    # no scope file means no caller can reach a local name by its credential (fail closed); local tokens still work
    scopes_text = scopes_path.read_text() if scopes_path.exists() else ""
    return {
        "socket": env["ROUTER_LOCAL_SOCKET"],
        "secret": Path(env["ROUTER_JWT_SECRET_FILE"]).read_bytes().strip(),
        "hosted": urllib.parse.urlsplit(env["ROUTER_HOSTED_URL"]),
        "tables": local_names,
        "routes": load_hosted_routes(Path(env["ROUTER_HOSTED_ROUTES"]).read_text(), local_names),
        "callers": load_caller_scopes(scopes_text, local_names),
    }


def handler(cfg):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def refuse(self, status):
            # the body (if any) is never read on a refusal, so the connection is closed rather than reused
            self.close_connection = True
            self.send_response(status)
            self.send_header("connection", "close")
            self.send_header("content-length", "0")
            self.end_headers()

        def send_error(self, code, message=None, explain=None):
            # BaseHTTPRequestHandler answers unknown verbs with 501 and malformed request lines with 400: both are refusals here
            self.refuse(405 if code == 501 else 400)

        def forward(self):
            if self.headers.get("transfer-encoding"):
                return self.refuse(400)          # chunked bodies are not supported; never leave one unread
            try:
                length = int(self.headers.get("content-length") or 0)
                if length < 0:
                    raise ValueError("negative length")
                decision, target = route(self.path, self.command, cfg["tables"], cfg["routes"])
            except ValueError:
                return self.refuse(400)
            except Refused as exc:
                return self.refuse(exc.status)
            body = self.rfile.read(length) if length else None
            if decision == "local":
                try:
                    _, name, _, _ = resolve(self.path)
                    _, minted = authorise_local(cfg["callers"], cfg["secret"], self.headers.get("authorization"),
                                                   self.headers.get("apikey"), name, self.command)
                except Refused as exc:
                    return self.refuse(exc.status)
                # the caller's own credential never reaches the local service: only the token the router decided on goes on
                headers = {k: v for k, v in self.headers.items() if k.lower() not in set(HOP) | {"authorization", "apikey"}}
                headers["Authorization"] = f"Bearer {minted}" if minted else self.headers.get("authorization")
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

        def refuse_method(self):
            self.refuse(405)

        do_GET = do_HEAD = do_POST = do_PATCH = do_DELETE = forward
        do_PUT = do_OPTIONS = do_TRACE = do_CONNECT = refuse_method

    return Handler


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), handler(settings(os.environ))).serve_forever()
