#!/usr/bin/env python3
"""Unit tests for local_guard (path decoding, routing, token checks) and the router's decisions. Run: python3 -B test_local_guard.py"""
import base64
import hashlib
import hmac
import json
import os
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import local_guard as g

LOCAL = frozenset({"intelligence_events", "alerts", "intel_search", "count_uncorroborated_events"})
SECRET = b"unit-test-secret-not-used-anywhere-else-0123456789"


def mint(role, secret=SECRET, exp_delta=3600, alg="HS256"):
    b = lambda d: base64.urlsafe_b64encode(d).rstrip(b"=").decode()
    head = b(json.dumps({"alg": alg, "typ": "JWT"}).encode())
    body = b(json.dumps({"role": role, "exp": int(time.time()) + exp_delta}).encode())
    sig = b(hmac.new(secret, f"{head}.{body}".encode(), hashlib.sha256).digest())
    return f"{head}.{body}.{sig}"


class Routing(unittest.TestCase):
    def kind(self, target):
        try:
            return g.route(target, LOCAL)[0]
        except g.Refused as exc:
            return f"refused {exc.status}"

    def test_plain_local_name_is_local(self):
        self.assertEqual(self.kind("/rest/v1/intelligence_events?select=event_id"), "local")

    def test_mixed_case_routes_on_lowercased_name(self):
        self.assertEqual(self.kind("/rest/v1/Intelligence_Events"), "local")
        self.assertEqual(g.route("/rest/v1/INTELLIGENCE_EVENTS", LOCAL)[1], "/rest/v1/intelligence_events")

    def test_percent_encoded_local_name_is_local_and_canonical(self):
        # %69 decodes to 'i'; the canonical target is what the upstream receives, never the raw name
        self.assertEqual(g.route("/rest/v1/%69ntelligence_events?limit=1", LOCAL), ("local", "/rest/v1/intelligence_events?limit=1"))
        self.assertEqual(self.kind("/rest/v1/%61lerts"), "local")
        self.assertEqual(self.kind("/rest/v1/%41LERTS"), "local")

    def test_encoded_dot_refused(self):
        self.assertEqual(self.kind("/rest/v1/%2e%2e/alerts"), "refused 400")
        self.assertEqual(self.kind("/rest/v1/%2e/alerts"), "refused 400")
        self.assertEqual(self.kind("/rest/v1/.%2e/alerts"), "refused 400")

    def test_literal_traversal_refused(self):
        self.assertEqual(self.kind("/rest/v1/../alerts"), "refused 400")
        self.assertEqual(self.kind("/rest/v1/./alerts"), "refused 400")
        self.assertEqual(self.kind("/rest/v1/alerts/../intelligence_events"), "refused 400")

    def test_encoded_slash_refused(self):
        self.assertEqual(self.kind("/rest/v1/intelligence_events%2Fextra"), "refused 400")
        self.assertEqual(self.kind("/rest/v1%2Fintelligence_events"), "refused 400")
        self.assertEqual(self.kind("/rest/v1/rpc%2Fcount_uncorroborated_events"), "refused 400")

    def test_double_encoded_refused(self):
        self.assertEqual(self.kind("/rest/v1/%2569ntelligence_events"), "refused 400")
        self.assertEqual(self.kind("/rest/v1/%252e%252e/alerts"), "refused 400")
        self.assertEqual(self.kind("/rest/v1/%252Fx"), "refused 400")

    def test_bad_escape_and_control_bytes_refused(self):
        self.assertEqual(self.kind("/rest/v1/%zz"), "refused 400")
        self.assertEqual(self.kind("/rest/v1/alerts%"), "refused 400")
        self.assertEqual(self.kind("/rest/v1/al%00erts"), "refused 400")
        self.assertEqual(self.kind("/rest/v1/al\x7ferts"), "refused 400")
        self.assertEqual(self.kind("/rest/v1/%ff%fe"), "refused 400")       # invalid UTF-8 after decode
        self.assertEqual(self.kind("/rest/v1/al%C3%A9rts"), "refused 400")  # non-ASCII name is malformed

    def test_empty_and_malformed_segments_refused(self):
        self.assertEqual(self.kind("/rest/v1/"), "refused 400")
        self.assertEqual(self.kind("/rest/v1//alerts"), "refused 400")
        self.assertEqual(self.kind("/rest/v1/alerts/"), "refused 400")
        self.assertEqual(self.kind("/rest/v1"), "refused 400")
        self.assertEqual(self.kind("/rest/v1/al;erts"), "refused 400")
        self.assertEqual(self.kind("/rest/v1/alerts%3Bdrop"), "refused 400")
        self.assertEqual(self.kind("/rest/v1/rpc/a/b"), "refused 400")

    def test_unknown_well_formed_name_goes_to_hosted_unchanged(self):
        # personal and health tables stay hosted; the raw target is forwarded as it was received
        self.assertEqual(g.route("/rest/v1/some_hosted_table?x=1", LOCAL), ("hosted", "/rest/v1/some_hosted_table?x=1"))
        self.assertEqual(g.route("/rest/v1/%73ome_hosted_table", LOCAL), ("hosted", "/rest/v1/%73ome_hosted_table"))

    def test_rpc_local_and_hosted(self):
        self.assertEqual(g.route("/rest/v1/rpc/count_uncorroborated_events", LOCAL)[0], "local")
        self.assertEqual(g.route("/rest/v1/rpc/%63ount_uncorroborated_events", LOCAL), ("local", "/rest/v1/rpc/count_uncorroborated_events"))
        self.assertEqual(g.route("/rest/v1/rpc/not_local_fn", LOCAL)[0], "hosted")

    def test_non_rest_paths_are_checked_but_not_routed_locally(self):
        self.assertEqual(g.route("/auth/v1/token", LOCAL), ("hosted", "/auth/v1/token"))
        self.assertEqual(self.kind("/storage/v1/%2e%2e/x"), "refused 400")

    def test_relative_target_refused(self):
        self.assertEqual(self.kind("rest/v1/alerts"), "refused 400")


class Tokens(unittest.TestCase):
    def test_valid_tokens_return_role(self):
        self.assertEqual(g.verify_local_token(mint("intel_app"), SECRET), "intel_app")
        self.assertEqual(g.verify_local_token(mint("intel_read"), SECRET), "intel_read")

    def test_wrong_secret_refused(self):
        self.assertIsNone(g.verify_local_token(mint("intel_app", secret=b"another-secret-entirely-0123456789abc"), SECRET))

    def test_other_roles_refused(self):
        for role in ("authenticator", "intel_anon", "postgres", "service_role", "authenticated"):
            self.assertIsNone(g.verify_local_token(mint(role), SECRET), role)

    def test_expired_refused(self):
        self.assertIsNone(g.verify_local_token(mint("intel_app", exp_delta=-5), SECRET))

    def test_alg_none_and_other_algorithms_refused(self):
        b = lambda d: base64.urlsafe_b64encode(d).rstrip(b"=").decode()
        body = b(json.dumps({"role": "intel_app", "exp": int(time.time()) + 600}).encode())
        self.assertIsNone(g.verify_local_token(f"{b(json.dumps({'alg': 'none', 'typ': 'JWT'}).encode())}.{body}.", SECRET))
        self.assertIsNone(g.verify_local_token(mint("intel_app", alg="HS512"), SECRET))

    def test_tampered_payload_refused(self):
        head, _, sig = mint("intel_read").split(".")
        forged = base64.urlsafe_b64encode(json.dumps({"role": "intel_app", "exp": int(time.time()) + 600}).encode()).rstrip(b"=").decode()
        self.assertIsNone(g.verify_local_token(f"{head}.{forged}.{sig}", SECRET))

    def test_hosted_service_key_and_garbage_refused(self):
        self.assertIsNone(g.verify_local_token("eyJhbGciOiJIUzI1NiJ9.hosted-service-key.signature", SECRET))
        self.assertIsNone(g.verify_local_token("", SECRET))
        self.assertIsNone(g.verify_local_token("not-a-jwt", SECRET))
        self.assertIsNone(g.verify_local_token("a.b.c", SECRET))

    def test_bearer_parsing(self):
        self.assertEqual(g.bearer("Bearer abc"), "abc")
        self.assertEqual(g.bearer("bearer  abc "), "abc")
        self.assertEqual(g.bearer("Basic abc"), "")
        self.assertEqual(g.bearer(None), "")

    def test_read_role_cannot_write(self):
        self.assertTrue(g.refuses_write("intel_read", "POST"))
        self.assertTrue(g.refuses_write("intel_read", "DELETE"))
        self.assertFalse(g.refuses_write("intel_read", "GET"))
        self.assertFalse(g.refuses_write("intel_app", "POST"))


class RouterDecisions(unittest.TestCase):
    """Drive the real router handler against a fake local socket and a fake hosted server; no network beyond loopback."""

    def setUp(self):
        import socket
        import tempfile
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer

        import router

        self.seen_local, self.seen_hosted = [], []
        tmp = Path(tempfile.mkdtemp())
        self.tables = tmp / "tables"
        self.tables.write_text("\n".join(sorted(LOCAL)))
        secret = tmp / "secret"
        secret.write_bytes(SECRET + b"\n")
        sock_path = str(tmp / "pgrst.sock")
        seen_local, seen_hosted = self.seen_local, self.seen_hosted

        class Local(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def do_GET(self):
                seen_local.append((self.path, self.headers.get("authorization"), self.headers.get("apikey")))
                self.send_response(200)
                self.send_header("content-length", "2")
                self.end_headers()
                self.wfile.write(b"[]")

            do_POST = do_DELETE = do_PATCH = do_GET

        class Hosted(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def do_GET(self):
                seen_hosted.append((self.path, self.headers.get("apikey")))
                self.send_response(200)
                self.send_header("content-length", "2")
                self.end_headers()
                self.wfile.write(b"{}")

        class UnixLocal(HTTPServer):
            address_family = socket.AF_UNIX

            def server_bind(self):
                self.socket.bind(sock_path)
                self.server_name, self.server_port = "localhost", 0

        self.local_srv = UnixLocal(sock_path, Local)
        self.hosted_srv = HTTPServer(("127.0.0.1", 0), Hosted)
        for srv in (self.local_srv, self.hosted_srv):
            threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(self.local_srv.server_close)
        self.addCleanup(self.local_srv.shutdown)
        self.addCleanup(self.hosted_srv.server_close)
        self.addCleanup(self.hosted_srv.shutdown)
        cfg = router.settings({
            "ROUTER_LOCAL_SOCKET": sock_path,
            "ROUTER_JWT_SECRET_FILE": str(secret),
            "ROUTER_HOSTED_URL": f"http://127.0.0.1:{self.hosted_srv.server_address[1]}",
            "ROUTER_TABLES": str(self.tables),
        })
        self.router = HTTPServer(("127.0.0.1", 0), router.handler(cfg))
        threading.Thread(target=self.router.serve_forever, daemon=True).start()
        self.addCleanup(self.router.server_close)
        self.addCleanup(self.router.shutdown)
        self.base = f"http://127.0.0.1:{self.router.server_address[1]}"

    def get(self, path, token=None, apikey=None):
        import urllib.error
        import urllib.request
        headers = {}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if apikey:
            headers["apikey"] = apikey
        req = urllib.request.Request(self.base + path, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:  # nosec B310 - loopback test server only
                return resp.status
        except urllib.error.HTTPError as exc:
            return exc.code

    def test_local_name_needs_local_token(self):
        self.assertEqual(self.get("/rest/v1/alerts"), 401)
        self.assertEqual(self.get("/rest/v1/alerts", token="hosted-service-key", apikey="hosted-service-key"), 401)
        self.assertEqual(self.seen_local, [])
        tok = mint("intel_read")
        self.assertEqual(self.get("/rest/v1/alerts", token=tok), 200)
        self.assertEqual(self.seen_local[-1][1], f"Bearer {tok}")

    def test_percent_encoded_local_name_is_served_locally_with_callers_token_only(self):
        tok = mint("intel_app")
        self.assertEqual(self.get("/rest/v1/%61lerts?select=id", token=tok, apikey="hosted-service-key"), 200)
        path, auth, apikey = self.seen_local[-1]
        self.assertEqual(path, "/alerts?select=id")
        self.assertEqual(auth, f"Bearer {tok}")
        self.assertIsNone(apikey)
        self.assertEqual(self.seen_hosted, [])

    def test_hosted_key_never_reaches_local_service(self):
        self.get("/rest/v1/intelligence_events", token="hosted-service-key", apikey="hosted-service-key")
        self.assertEqual(self.seen_local, [])

    def test_read_token_cannot_write_locally(self):
        import urllib.error
        import urllib.request
        req = urllib.request.Request(self.base + "/rest/v1/alerts", method="POST", data=b"{}",
                                     headers={"Authorization": f"Bearer {mint('intel_read')}", "content-type": "application/json"})
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req, timeout=10)  # nosec B310 - loopback test server only
        self.assertEqual(ctx.exception.code, 403)
        self.assertEqual(self.seen_local, [])

    def test_refused_shapes_never_reach_either_store(self):
        tok = mint("intel_app")
        for path in ("/rest/v1/%2e%2e/alerts", "/rest/v1/%2569ntelligence_events", "/rest/v1/%2F", "/rest/v1/alerts%2Fx"):
            self.assertEqual(self.get(path, token=tok), 400, path)
        self.assertEqual(self.seen_local, [])
        self.assertEqual(self.seen_hosted, [])

    def test_unknown_name_goes_hosted_unchanged_and_local_token_is_not_sent(self):
        self.assertEqual(self.get("/rest/v1/personal_table?x=1", token=mint("intel_app"), apikey="hosted-service-key"), 200)
        self.assertEqual(self.seen_hosted, [("/rest/v1/personal_table?x=1", "hosted-service-key")])
        self.assertEqual(self.seen_local, [])


if __name__ == "__main__":
    os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")
    unittest.main(verbosity=2)
