"""The routing front of the local intelligence store: which store a request reaches and which credential travels with it.
SYNTHETIC; loopback and a unix socket only."""
import base64
import hashlib
import hmac
import json
import socketserver
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "deploy" / "intel-storage" / "operational"))
import router

SECRET = b"router-test-secret-0123456789abcdef"


def _mint(role):
    b = lambda d: base64.urlsafe_b64encode(d).rstrip(b"=").decode()
    head = b(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    body = b(json.dumps({"role": role, "exp": int(time.time()) + 3600}).encode())
    sig = b(hmac.new(SECRET, f"{head}.{body}".encode(), hashlib.sha256).digest())
    return f"{head}.{body}.{sig}"


LOCAL_TOKEN = _mint("intel_app")


def recorder(seen, label):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def address_string(self):
            return "test"

        def do_GET(self):
            seen.append((label, self.path, self.headers.get("authorization")))
            self.send_response(200)
            self.send_header("content-length", "2")
            self.end_headers()
            self.wfile.write(b"[]")

    return Handler


@pytest.fixture
def front(tmp_path):
    seen, servers = [], []

    def serve(server):
        servers.append(server)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return server

    class UnixServer(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
        daemon_threads = True

    sock = str(tmp_path / "s")
    serve(UnixServer(sock, recorder(seen, "local")))
    hosted = serve(ThreadingHTTPServer(("127.0.0.1", 0), recorder(seen, "hosted")))
    cfg = {"socket": sock, "secret": SECRET, "tables": frozenset({"intelligence_events", "count_uncorroborated_events"}),
           "hosted": urllib.parse.urlsplit(f"http://127.0.0.1:{hosted.server_address[1]}"),
           "routes": frozenset({"/rest/v1/health_signals", "/rest/v1/core_events", "/auth/v1/token"}),
           "identity": None}
    gate = serve(ThreadingHTTPServer(("127.0.0.1", 0), router.handler(cfg)))
    cfg["_gate_port"] = gate.server_address[1]

    def get(path, key="platform-key"):
        request = urllib.request.Request(f"http://127.0.0.1:{gate.server_address[1]}{path}", headers={"Authorization": f"Bearer {key}"})
        try:
            with urllib.request.urlopen(request, timeout=5) as response:  # nosec B310 - loopback
                return response.status
        except urllib.error.HTTPError as exc:
            return exc.code

    yield get, seen, cfg
    for server in servers:
        server.shutdown()
        server.server_close()


def test_a_local_table_goes_local_with_the_local_token(front):
    get, seen, _ = front
    assert get("/rest/v1/intelligence_events?select=event_id", LOCAL_TOKEN) == 200
    assert get("/rest/v1/rpc/count_uncorroborated_events", LOCAL_TOKEN) == 200
    assert [(s[0], s[2]) for s in seen] == [("local", f"Bearer {LOCAL_TOKEN}")] * 2


def test_everything_else_goes_hosted_with_the_callers_own_key(front):
    get, seen, _ = front
    for path in ("/rest/v1/health_signals", "/rest/v1/core_events", "/auth/v1/token"):
        assert get(path, "whatever") == 200
    assert {(s[0], s[2]) for s in seen} == {("hosted", "Bearer whatever")}


def test_an_unlisted_name_is_refused_and_reaches_neither_store(front):
    get, seen, _ = front
    assert get("/rest/v1/intelligence_events_provenance_bak_20261124", "whatever") == 404
    assert seen == []


def test_a_local_table_is_refused_without_the_service_key(front):
    get, seen, _ = front
    assert get("/rest/v1/intelligence_events", "anonymous-key") == 401
    assert seen == []


def test_an_encoded_name_is_never_treated_as_local(front):
    get, seen, _ = front
    assert get("/rest/v1/intelligence%5Fevents", "anonymous-key") == 401
    assert seen == []


def test_an_unavailable_local_store_does_not_fall_back_to_hosted(front):
    get, seen, cfg = front
    cfg["socket"] = cfg["socket"] + "-gone"
    assert get("/rest/v1/intelligence_events", LOCAL_TOKEN) == 503
    assert seen == []



UNIT_KEY = "unit-service-credential-digest-test"
LOCAL_TOKEN_TEST = "unit-local-caller-token-test"
OTHER_KEY = "other-group-credential-digest-test"


def _identity_group():
    import sys as _s
    _s.path.insert(0, str(Path(__file__).resolve().parents[1] / "deploy" / "intel-storage" / "operational"))
    import json as _j

    import local_guard as g
    text = _j.dumps({"xo-bot": {"port": 18440, "role": "intel_g_xo_bot",
                                "credential_digests": [g.credential_digest(UNIT_KEY)],
                                "local_caller_digest": g.credential_digest(LOCAL_TOKEN_TEST),
                                "tables": {"intelligence_events": ["select", "insert"]}}})
    return g.load_identities(text, frozenset({"intelligence_events", "count_uncorroborated_events"}))["xo-bot"]


def _raw_get(port, path, headers, method="GET"):
    import http.client as hc
    conn = hc.HTTPConnection("127.0.0.1", port, timeout=5)
    conn.request(method, path, headers=headers)
    status = conn.getresponse().status
    conn.close()
    return status


def test_identity_listener_serves_its_own_credential_and_table_only(front):
    _get, seen, cfg = front
    cfg["identity"] = _identity_group()
    assert _raw_get(cfg["_gate_port"], "/rest/v1/intelligence_events?limit=1", {"apikey": UNIT_KEY, "X-Intel-Caller": LOCAL_TOKEN_TEST}) == 200
    auth = seen[-1][2]
    assert auth.startswith("Bearer ") and UNIT_KEY not in auth and "intelligence" not in auth
    assert UNIT_KEY not in seen[-1][1]


def test_identity_listener_refuses_another_groups_credential_and_reaches_no_store(front):
    _get, seen, cfg = front
    cfg["identity"] = _identity_group()
    before = len(seen)
    assert _raw_get(cfg["_gate_port"], "/rest/v1/intelligence_events?limit=1", {"apikey": OTHER_KEY, "X-Intel-Caller": LOCAL_TOKEN_TEST}) == 401
    assert _raw_get(cfg["_gate_port"], "/rest/v1/intelligence_events?limit=1", {"apikey": UNIT_KEY}) == 401   # hosted credential alone
    assert _raw_get(cfg["_gate_port"], "/rest/v1/intelligence_events?limit=1", {"apikey": UNIT_KEY, "X-Intel-Caller": "other-group-token"}) == 401
    assert len(seen) == before


def test_identity_listener_refuses_out_of_scope_table_and_operation(front):
    _get, seen, cfg = front
    cfg["identity"] = _identity_group()
    before = len(seen)
    assert _raw_get(cfg["_gate_port"], "/rest/v1/count_uncorroborated_events", {"apikey": UNIT_KEY, "X-Intel-Caller": LOCAL_TOKEN_TEST}) == 403
    assert _raw_get(cfg["_gate_port"], "/rest/v1/intelligence_events?limit=1", {"apikey": UNIT_KEY, "X-Intel-Caller": LOCAL_TOKEN_TEST}, method="DELETE") == 403
    assert len(seen) == before
