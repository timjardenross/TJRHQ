"""The third-party key ingestion helper: the value reaches only the Infisical request body and is never printed."""
import importlib.util
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("store3p", Path(__file__).resolve().parents[1] / "tools" / "ops" / "store_third_party_secret.py")
store3p = importlib.util.module_from_spec(spec)
spec.loader.exec_module(store3p)

SECRET = "k3y-VALUE-0123456789abcdef"


@pytest.fixture
def infisical():
    seen = []
    exists = set()

    class Handler(BaseHTTPRequestHandler):
        def _reply(self, code):
            self.send_response(code)
            self.end_headers()
            if code == 400:
                self.wfile.write(b"Secret already exists")

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append((self.command, self.path, body, self.headers.get("Authorization")))
            code = 200 if self.command == "PATCH" else 400 if self.path.startswith("/v3/secrets/raw/") and self.path in exists else 201
            if self.path.startswith("/v3/secrets/raw/"):
                exists.add(self.path)
            self._reply(code)

        do_PATCH = do_POST

        def log_message(self, *a):
            pass
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}", seen
    httpd.shutdown()


def test_the_value_goes_only_into_the_request_body_to_the_third_party_folder(infisical):
    domain, seen = infisical
    assert store3p.store("TFNSW_OPEN_DATA_API_KEY", SECRET, domain=domain, token="tok", project="p") == "stored"
    folder, secret = seen
    assert folder[1] == "/v1/folders" and secret[1] == "/v3/secrets/raw/TFNSW_OPEN_DATA_API_KEY"
    assert secret[2]["secretPath"] == "/third-party-keys" and secret[2]["secretValue"] == SECRET and secret[3] == "Bearer tok"
    assert SECRET not in json.dumps(folder[2])


def test_an_existing_secret_is_not_overwritten_unless_replace_is_asked_for(infisical):
    domain, seen = infisical
    assert store3p.store("VIC_OPEN_DATA_TOKEN", SECRET, domain=domain, token="t", project="p") == "stored"
    assert store3p.store("VIC_OPEN_DATA_TOKEN", "another-value-123", domain=domain, token="t", project="p") == "exists"
    assert store3p.store("VIC_OPEN_DATA_TOKEN", "another-value-123", domain=domain, token="t", project="p", replace=True) == "stored"
    assert [c[0] for c in seen if c[1].startswith("/v3/")] == ["POST", "POST", "POST", "PATCH"]


def test_bad_names_and_values_are_refused_without_a_request(infisical):
    domain, seen = infisical
    for name, value in (("lower_case", SECRET), ("X", SECRET), ("GOOD_NAME", ""), ("GOOD_NAME", "short"), ("GOOD_NAME", "two\nlines-1234567")):
        assert store3p.store(name, value, domain=domain, token="t", project="p") in ("bad name", "bad value")
    assert seen == []


def test_the_command_prints_the_name_and_length_but_never_the_value(infisical, monkeypatch, capsys):
    domain, _ = infisical
    monkeypatch.setenv("DOMAIN", domain)
    monkeypatch.setenv("INFISICAL_TOKEN", "tok")
    monkeypatch.setenv("PROJECT_ID", "p")
    monkeypatch.setattr("sys.stdin", __import__("io").StringIO(SECRET + "\n"))
    monkeypatch.setattr("sys.argv", ["store", "TFNSW_OPEN_DATA_API_KEY"])
    assert store3p.main() == 0
    out = capsys.readouterr().out
    assert "TFNSW_OPEN_DATA_API_KEY: stored" in out and f"length {len(SECRET)}" in out and SECRET not in out


def test_a_bad_request_that_is_not_an_existing_secret_is_an_error_not_exists(infisical, monkeypatch):
    domain, _ = infisical
    monkeypatch.setattr(store3p, "_call_full", lambda *a, **k: (400, "validation failed") if "/v3/" in a[3] else (201, ""))
    assert store3p.store("GOOD_NAME", SECRET, domain=domain, token="t", project="p") == "error 400"
