#!/usr/bin/env python3
"""The process-level local caller header (callershim/sitecustomize.py). Synthetic values only. Run: python3 -B test_callershim.py"""
import http.server
import os
import subprocess
import sys
import threading
import unittest
from pathlib import Path

SHIM = str(Path(__file__).resolve().parent / "callershim")
CLIENT = r'''
import sys, urllib.request
out = []
def get(url):
    return urllib.request.urlopen(url, timeout=5).read().decode()
out.append(get(sys.argv[1]))
try:
    import requests
    out.append(requests.get(sys.argv[1], timeout=5).text)
except ImportError:
    out.append("requests-missing")
try:
    import httpx
    out.append(httpx.get(sys.argv[1], timeout=5).text)
except ImportError:
    out.append("httpx-missing")
print("|".join(out))
'''


class Echo(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = (self.headers.get("X-Intel-Caller") or "none").encode()
        self.send_response(200)
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


class Shim(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Echo)
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def run_client(self, url, port, token):
        env = {k: v for k, v in os.environ.items() if k not in ("TJRHQ_LOCAL_PORT", "TJRHQ_LOCAL_CALLER")}
        env["PYTHONPATH"] = SHIM
        if token is not None:
            env["TJRHQ_LOCAL_PORT"] = str(port)
            env["TJRHQ_LOCAL_CALLER"] = token
        proc = subprocess.run([sys.executable, "-B", "-c", CLIENT, url], env=env, capture_output=True, text=True, timeout=60, check=False)
        self.assertEqual(proc.returncode, 0, proc.stderr[-400:])
        return proc.stdout.strip().split("|")

    def test_header_added_for_this_group_port_by_every_client(self):
        got = self.run_client(f"http://127.0.0.1:{self.port}/x", self.port, "synthetic-token")
        for value in got:
            self.assertIn(value, ("synthetic-token", "requests-missing", "httpx-missing"))
        self.assertIn("synthetic-token", got)

    def test_no_header_when_not_configured(self):
        got = self.run_client(f"http://127.0.0.1:{self.port}/x", self.port, None)
        self.assertTrue(all(v in ("none", "requests-missing", "httpx-missing") for v in got), got)

    def test_no_header_to_any_other_port(self):
        other = self.port + 1 if self.port < 65000 else self.port - 1
        got = self.run_client(f"http://127.0.0.1:{self.port}/x", other, "synthetic-token")
        self.assertTrue(all(v in ("none", "requests-missing", "httpx-missing") for v in got), got)


if __name__ == "__main__":
    unittest.main(verbosity=1)
