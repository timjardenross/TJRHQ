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
# the explicit hosted pass-through list used by these tests (a stand-in, not the production list)
HOSTED = frozenset({"/rest/v1/personal_table", "/rest/v1/rpc/hosted_fn", "/auth/v1/token"})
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
            return g.route(target, "GET", LOCAL, HOSTED)[0]
        except g.Refused as exc:
            return f"refused {exc.status}"

    def test_plain_local_name_is_local(self):
        self.assertEqual(self.kind("/rest/v1/intelligence_events?select=event_id"), "local")

    def test_mixed_case_routes_on_lowercased_name(self):
        self.assertEqual(self.kind("/rest/v1/Intelligence_Events"), "local")
        self.assertEqual(g.route("/rest/v1/INTELLIGENCE_EVENTS", "GET", LOCAL, HOSTED)[1], "/rest/v1/intelligence_events")

    def test_percent_encoded_local_name_is_local_and_canonical(self):
        # %69 decodes to 'i'; the canonical target is what the upstream receives, never the raw name
        self.assertEqual(g.route("/rest/v1/%69ntelligence_events?limit=1", "GET", LOCAL, HOSTED), ("local", "/rest/v1/intelligence_events?limit=1"))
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

    def test_unknown_well_formed_name_is_refused_not_forwarded(self):
        # no fallback: a name that is neither local nor on the explicit hosted list is denied with 404
        self.assertEqual(self.kind("/rest/v1/some_unknown_table?x=1"), "refused 404")
        self.assertEqual(self.kind("/rest/v1/%73ome_unknown_table"), "refused 404")
        self.assertEqual(self.kind("/rest/v1/rpc/not_local_fn"), "refused 404")

    def test_listed_hosted_names_pass_through_canonically(self):
        self.assertEqual(g.route("/rest/v1/personal_table?x=1", "GET", LOCAL, HOSTED), ("hosted", "/rest/v1/personal_table?x=1"))
        self.assertEqual(g.route("/rest/v1/%70ersonal_table", "GET", LOCAL, HOSTED), ("hosted", "/rest/v1/personal_table"))
        self.assertEqual(g.route("/rest/v1/rpc/hosted_fn", "POST", LOCAL, HOSTED), ("hosted", "/rest/v1/rpc/hosted_fn"))

    def test_rpc_local_and_hosted(self):
        self.assertEqual(g.route("/rest/v1/rpc/count_uncorroborated_events", "POST", LOCAL, HOSTED)[0], "local")
        self.assertEqual(g.route("/rest/v1/rpc/%63ount_uncorroborated_events", "POST", LOCAL, HOSTED),
                         ("local", "/rest/v1/rpc/count_uncorroborated_events"))

    def test_non_rest_paths_need_an_explicit_listing(self):
        self.assertEqual(g.route("/auth/v1/token", "POST", LOCAL, HOSTED), ("hosted", "/auth/v1/token"))
        self.assertEqual(self.kind("/auth/v1/admin/users"), "refused 404")
        self.assertEqual(self.kind("/storage/v1/object/x"), "refused 404")
        self.assertEqual(self.kind("/storage/v1/%2e%2e/x"), "refused 400")
        self.assertEqual(self.kind("/AUTH/v1/%2fx"), "refused 400")
        self.assertEqual(self.kind("/"), "refused 404")

    def test_unsupported_methods_refused_before_routing(self):
        for method in ("PUT", "OPTIONS", "TRACE", "CONNECT", "PROPFIND", "get"):
            with self.assertRaises(g.Refused) as ctx:
                g.route("/rest/v1/alerts", method, LOCAL, HOSTED)
            self.assertEqual(ctx.exception.status, 405, method)
        with self.assertRaises(g.Refused) as ctx:
            g.route("/rest/v1/personal_table", "PUT", LOCAL, HOSTED)
        self.assertEqual(ctx.exception.status, 405)

    def test_hosted_list_parsing_fails_closed(self):
        ok = g.load_hosted_routes("# comment\n/rest/v1/personal_table  # trailing\n\n/auth/v1/token\n", LOCAL)
        self.assertEqual(ok, frozenset({"/rest/v1/personal_table", "/auth/v1/token"}))
        self.assertEqual(g.load_hosted_routes("# only comments\n", LOCAL), frozenset())
        for bad in ("/rest/v1/alerts", "/rest/v1/rpc/count_uncorroborated_events", "/REST/v1/x", "rest/v1/x",
                    "/rest/v1/a/b", "/rest/v1/", "/auth/v1/%2e", "/auth/v1/x?y=1"):
            with self.assertRaises(ValueError, msg=bad):
                g.load_hosted_routes(bad + "\n", LOCAL)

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


class FrontDecisions(unittest.TestCase):
    """The local front (rest_proxy) refuses everything that is not a local name; no request reaches a socket for a refusal."""

    def setUp(self):
        import threading
        from http.server import HTTPServer

        import rest_proxy

        srv = HTTPServer(("127.0.0.1", 0), rest_proxy.handler("/nonexistent/pgrst.sock", LOCAL))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        self.base = f"http://127.0.0.1:{srv.server_address[1]}"

    def status(self, path, method="GET"):
        import urllib.error
        import urllib.request
        req = urllib.request.Request(self.base + path, method=method, data=b"{}" if method != "GET" else None)
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:  # nosec B310 - loopback test server only
                return resp.status
        except urllib.error.HTTPError as exc:
            return exc.code

    def test_front_refuses_non_local_and_malformed_before_any_upstream_call(self):
        self.assertEqual(self.status("/rest/v1/personal_table"), 404)
        self.assertEqual(self.status("/rest/v1/rpc/hosted_fn"), 404)
        self.assertEqual(self.status("/auth/v1/token", "POST"), 404)
        self.assertEqual(self.status("/rest/v1/%2e%2e/alerts"), 400)
        self.assertEqual(self.status("/rest/v1/%2569ntelligence_events"), 400)
        self.assertEqual(self.status("/rest/v1/alerts", "PUT"), 405)
        self.assertEqual(self.status("/rest/v1/alerts", "OPTIONS"), 405)

    def test_front_local_name_with_unreachable_service_is_503_not_fallback(self):
        self.assertEqual(self.status("/rest/v1/alerts"), 503)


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
        self.routes = tmp / "hosted_routes.txt"
        self.routes.write_text("\n".join(sorted(HOSTED)) + "\n")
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

            do_POST = do_GET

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
            "ROUTER_HOSTED_ROUTES": str(self.routes),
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

    def test_listed_hosted_name_passes_through_with_callers_key_and_no_local_token(self):
        self.assertEqual(self.get("/rest/v1/%70ersonal_table?x=1", token=mint("intel_app"), apikey="hosted-service-key"), 200)
        self.assertEqual(self.seen_hosted, [("/rest/v1/personal_table?x=1", "hosted-service-key")])
        self.assertEqual(self.seen_local, [])

    def test_listed_auth_route_passes_through(self):
        self.assertEqual(self.get("/auth/v1/token?grant_type=x", apikey="hosted-service-key"), 200)
        self.assertEqual(self.seen_hosted, [("/auth/v1/token?grant_type=x", "hosted-service-key")])
        self.assertEqual(self.seen_local, [])

    def test_unlisted_name_is_denied_and_reaches_neither_store(self):
        # an unknown name with a valid hosted key used to fall through to hosted; it is now a 404
        self.assertEqual(self.get("/rest/v1/some_unlisted_table?x=1", token=mint("intel_app"), apikey="hosted-service-key"), 404)
        self.assertEqual(self.get("/rest/v1/rpc/unlisted_fn", token=mint("intel_app"), apikey="hosted-service-key"), 404)
        self.assertEqual(self.get("/storage/v1/object/x", apikey="hosted-service-key"), 404)
        self.assertEqual(self.seen_hosted, [])
        self.assertEqual(self.seen_local, [])

    def test_unsupported_methods_are_405_and_reach_nothing(self):
        import urllib.error
        import urllib.request
        for method in ("PUT", "OPTIONS", "TRACE", "PROPFIND"):
            for path in ("/rest/v1/alerts", "/rest/v1/personal_table", "/auth/v1/token"):
                req = urllib.request.Request(self.base + path, method=method, data=b"{}",
                                             headers={"Authorization": f"Bearer {mint('intel_app')}", "apikey": "hosted-service-key"})
                with self.assertRaises(urllib.error.HTTPError, msg=f"{method} {path}") as ctx:
                    urllib.request.urlopen(req, timeout=10)  # nosec B310 - loopback test server only
                self.assertEqual(ctx.exception.code, 405, f"{method} {path}")
        self.assertEqual(self.seen_local, [])
        self.assertEqual(self.seen_hosted, [])

    def test_malformed_framing_is_refused(self):
        import http.client
        conn = http.client.HTTPConnection("127.0.0.1", self.router.server_address[1], timeout=10)
        conn.request("POST", "/rest/v1/alerts", body=b"{}", headers={"Authorization": f"Bearer {mint('intel_app')}",
                                                                      "Content-Length": "abc"})
        self.assertEqual(conn.getresponse().status, 400)
        conn.close()
        conn = http.client.HTTPConnection("127.0.0.1", self.router.server_address[1], timeout=10)
        conn.putrequest("POST", "/rest/v1/alerts")
        conn.putheader("Transfer-Encoding", "chunked")
        conn.putheader("Authorization", f"Bearer {mint('intel_app')}")
        conn.endheaders()
        conn.send(b"2\r\n{}\r\n0\r\n\r\n")
        self.assertEqual(conn.getresponse().status, 400)
        conn.close()
        self.assertEqual(self.seen_local, [])

    def test_unknown_verb_is_refused_as_405(self):
        import http.client
        conn = http.client.HTTPConnection("127.0.0.1", self.router.server_address[1], timeout=10)
        conn.request("FOO", "/rest/v1/alerts")
        self.assertEqual(conn.getresponse().status, 405)
        conn.close()
        self.assertEqual(self.seen_local, [])

    def test_routes_config_refuses_missing_or_overlapping_lists(self):
        import router
        env = {
            "ROUTER_LOCAL_SOCKET": "/nonexistent.sock",
            "ROUTER_JWT_SECRET_FILE": str(self.tables.parent / "secret"),
            "ROUTER_HOSTED_URL": "http://127.0.0.1:9",
            "ROUTER_TABLES": str(self.tables),
        }
        with self.assertRaises(KeyError):
            router.settings(env)
        overlap = self.tables.parent / "overlap.txt"
        overlap.write_text("/rest/v1/alerts\n")
        env["ROUTER_HOSTED_ROUTES"] = str(overlap)
        with self.assertRaises(ValueError):
            router.settings(env)


class RouteClassification(unittest.TestCase):
    """The shipped lists, read from the repository. Decisions of 6 Dec 2026: alert_sites hosted; intelligence_notes local;
    intelligence_health_correlations hosted."""

    HERE = Path(__file__).resolve().parent

    def setUp(self):
        self.local = frozenset(x.strip() for x in (self.HERE / "local_names.txt").read_text().split() if x.strip())
        self.hosted = g.load_hosted_routes((self.HERE / "hosted_routes.txt").read_text(), self.local)

    def test_monitoring_set_is_local_and_never_a_hosted_pass_through(self):
        # DB decision 3, 8 Dec 2026: one authoritative location per table; the set moves with every retained reader and writer
        for name in ("domain_registry", "domain_heartbeats", "domain_heartbeats_latest", "domain_heartbeat_latest",
                     "verification_state"):
            self.assertIn(name, self.local)
            self.assertNotIn(f"/rest/v1/{name}", self.hosted)
            self.assertEqual(g.route(f"/rest/v1/{name}?select=*", "GET", self.local, self.hosted)[0], "local")

    def test_alert_sites_is_hosted_and_routed_there(self):
        self.assertNotIn("alert_sites", self.local)
        self.assertIn("/rest/v1/alert_sites", self.hosted)
        self.assertEqual(g.route("/rest/v1/alert_sites?active=eq.true", "GET", self.local, self.hosted),
                         ("hosted", "/rest/v1/alert_sites?active=eq.true"))

    def test_intelligence_notes_stays_hosted_for_initial_cutover(self):
        # 6 Dec decision: whole notes interface retained hosted; eligible-note migration deferred.
        self.assertNotIn("intelligence_notes", self.local)
        self.assertIn("/rest/v1/intelligence_notes", self.hosted)
        self.assertEqual(g.route("/rest/v1/intelligence_notes", "GET", self.local, self.hosted)[0], "hosted")

    def test_health_correlations_is_hosted_and_never_local(self):
        self.assertNotIn("intelligence_health_correlations", self.local)
        self.assertIn("/rest/v1/intelligence_health_correlations", self.hosted)
        self.assertEqual(g.route("/rest/v1/intelligence_health_correlations", "POST", self.local, self.hosted)[0], "hosted")

    def test_no_name_is_on_both_lists_and_unlisted_names_are_refused(self):
        self.assertFalse({n for n in self.local if f"/rest/v1/{n}" in self.hosted})
        with self.assertRaises(g.Refused):
            g.route("/rest/v1/alert_sites_typo", "GET", self.local, self.hosted)

    def test_local_names_are_defined_in_the_local_schema(self):
        sql = (self.HERE / "schema.sql").read_text() + (self.HERE / "search.sql").read_text()
        # tables moved local after schema.sql was generated are defined by their own add_<name>.sql (DB decision 3)
        sql += "".join(p.read_text() for p in sorted(self.HERE.glob("add_*.sql")))
        import re
        defined = set(re.findall(r"CREATE (?:OR REPLACE\s+)?(?:TABLE|VIEW|MATERIALIZED VIEW|FUNCTION)\s+(?:IF NOT EXISTS\s+)?public\.(\w+)", sql, re.IGNORECASE))
        missing = sorted(n for n in self.local if n not in defined)
        self.assertEqual(missing, [], "local names with no local definition")


class IdentityGrantsMatchRolesSql(unittest.TestCase):
    """identities.template.json (what the router lets a group do) and identity_roles.sql (what the database lets its role do)
    must agree table by table, including the amendment blocks a re-run keeps. Functions are granted as execute, not table
    operations, so they are compared by name only."""
    HERE = Path(__file__).resolve().parent

    def _sql_grants(self):
        import re
        sql = (self.HERE / "identity_roles.sql").read_text()
        tables, functions = set(), set()
        for ops, table, roles in re.findall(r"^grant ([a-z, ]+) on table public\.(\w+) to ([\w, ]+);", sql, re.MULTILINE):
            for role in roles.split(","):
                for op in ops.split(","):
                    tables.add((role.strip(), table, op.strip()))
        for name, roles in re.findall(r"^grant execute on function public\.(\w+)\([^)]*\) to ([\w, ]+);", sql, re.MULTILINE):
            for role in roles.split(","):
                functions.add((role.strip(), name))
        return tables, functions

    def test_template_and_roles_sql_grant_the_same_table_operations(self):
        template = json.loads((self.HERE / "identities.template.json").read_text())
        tables, functions = self._sql_grants()
        expected = set()
        for group in template.values():
            for name, ops in group["tables"].items():
                if (group["role"], name) in functions:
                    continue
                expected.update((group["role"], name, op) for op in ops)
        self.assertEqual(sorted(expected - tables), [], "granted by the router but not by identity_roles.sql")
        self.assertEqual(sorted(tables - expected), [], "granted by identity_roles.sql but not by the router")

    def test_no_identity_may_delete_core_events(self):
        tables, _ = self._sql_grants()
        self.assertFalse({t for t in tables if t[1] == "core_events" and t[2] == "delete"})
        roles = {t[0] for t in tables if t[1] == "core_events"}
        self.assertEqual(roles, {"intel_g_scheduler", "intel_g_xo_bot", "intel_g_context"})


if __name__ == "__main__":
    os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")
    unittest.main(verbosity=2)
