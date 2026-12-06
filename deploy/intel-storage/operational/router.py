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
    LOCAL_CALLER_HEADER,
    Refused,
    authorise_identity,
    bearer,
    load_hosted_routes,
    load_identities,
    refuses_write,
    resolve,
    route,
    verify_local_token,
)
from rest_proxy import HOP, PREFIX, Upstream


def settings(env) -> dict:
    local_names = frozenset(Path(env["ROUTER_TABLES"]).read_text().split())
    cfg = {
        "socket": env["ROUTER_LOCAL_SOCKET"],
        "secret": Path(env["ROUTER_JWT_SECRET_FILE"]).read_bytes().strip(),
        "hosted": urllib.parse.urlsplit(env["ROUTER_HOSTED_URL"]),
        "tables": local_names,
        "routes": load_hosted_routes(Path(env["ROUTER_HOSTED_ROUTES"]).read_text(), local_names),
        "identity": None,
    }
    group = env.get("ROUTER_IDENTITY", "")
    if group:
        # identity mode: this listener serves one service group only, on the port the identity file gives it
        identities = load_identities(Path(env["ROUTER_IDENTITIES"]).read_text(), local_names)
        if group not in identities:
            raise ValueError(f"no identity named {group}")
        cfg["identity"] = identities[group]
        cfg["port"] = identities[group]["port"]
    return cfg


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
                    if cfg["identity"] is not None:
                        # the group's credential is checked and dropped; the local service gets the group's own token only
                        token = authorise_identity(cfg["identity"], self.headers.get("authorization"),
                                                   self.headers.get("apikey"), name, self.command, cfg["secret"],
                                                   local_caller=self.headers.get(LOCAL_CALLER_HEADER))
                        headers = {k: v for k, v in self.headers.items() if k.lower() not in set(HOP) | {"authorization", LOCAL_CALLER_HEADER}}
                        headers["Authorization"] = f"Bearer {token}"
                    else:
                        # operator listener: a local service token from mint_token.py, as before
                        role = verify_local_token(bearer(self.headers.get("authorization")), cfg["secret"])
                        if role is None:
                            raise Refused(401, "no local token")
                        if refuses_write(role, self.command):
                            raise Refused(403, "read role cannot write")
                        headers = {k: v for k, v in self.headers.items() if k.lower() not in set(HOP) | {LOCAL_CALLER_HEADER}}
                except Refused as exc:
                    return self.refuse(exc.status)
                upstream, path = Upstream(cfg["socket"]), target[len(PREFIX):]
            else:
                hosted = cfg["hosted"]
                kind = http.client.HTTPSConnection if hosted.scheme == "https" else http.client.HTTPConnection
                upstream, path = kind(hosted.hostname, hosted.port, timeout=60), target
                headers = {k: v for k, v in self.headers.items() if k.lower() not in {"connection", "host", "content-length", "transfer-encoding", LOCAL_CALLER_HEADER}}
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
    cfg = settings(os.environ)
    port = cfg.get("port") or int(sys.argv[1])
    ThreadingHTTPServer(("127.0.0.1", port), handler(cfg)).serve_forever()
