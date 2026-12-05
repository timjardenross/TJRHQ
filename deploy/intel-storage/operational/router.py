#!/usr/bin/env python3
"""Loopback front that sends intelligence tables to the local store and everything else to the hosted service, unchanged.

The platform keeps one base address (this one) and its existing key, so no reader changes and one setting reverts. A request for a
local table is accepted only with the platform's service key; the local token is then substituted, so the hosted key never reaches
the local service and the local token never leaves this host. A portal user token or the anonymous key is refused for local tables.

router.py <port>, environment: ROUTER_LOCAL_SOCKET, ROUTER_LOCAL_TOKEN_FILE, ROUTER_HOSTED_URL, ROUTER_ACCEPT_KEY_FILE,
ROUTER_TABLES (file of local table, view and function names). Binds 127.0.0.1 only. Nothing is logged.
"""
import hmac
import http.client
import os
import re
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rest_proxy import HOP, PREFIX, Upstream

NAME = re.compile(rf"^{PREFIX}/(?:rpc/)?([a-z0-9_]+)(?:[/?]|$)")


def settings(env) -> dict:
    return {
        "socket": env["ROUTER_LOCAL_SOCKET"],
        "token": Path(env["ROUTER_LOCAL_TOKEN_FILE"]).read_text().strip(),
        "accept": Path(env["ROUTER_ACCEPT_KEY_FILE"]).read_text().strip(),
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
            # the name is read from the undecoded path; anything encoded in it does not match and so is never treated as local
            match = NAME.match(self.path)
            local = bool(match and match.group(1) in cfg["tables"])
            if local:
                presented = (self.headers.get("authorization") or "").removeprefix("Bearer ").strip()
                if not hmac.compare_digest(presented.encode(), cfg["accept"].encode()):
                    return self.refuse(401)
                headers = {k: v for k, v in self.headers.items() if k.lower() not in HOP | {"authorization"}}
                headers["Authorization"] = f"Bearer {cfg['token']}"
                upstream, path = Upstream(cfg["socket"]), self.path[len(PREFIX):]
            else:
                hosted = cfg["hosted"]
                kind = http.client.HTTPSConnection if hosted.scheme == "https" else http.client.HTTPConnection
                upstream, path = kind(hosted.hostname, hosted.port, timeout=60), self.path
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
