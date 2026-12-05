#!/usr/bin/env python3
"""Routing matrix for the local router, run ONLY inside a wrapper child so the credentials exist only in that process:
    run-with-infisical-bot.sh xo -- python3 -I routing_matrix.py [router_port]
Prints case name, HTTP status, expected status and PASS/FAIL. Never prints a credential. Writes are empty batches ([]), so no row
is created. Exit status 1 if any case differs from its expectation."""
import http.client
import json
import os
import sys

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 18430
SERVICE = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "")
ANON = os.environ.get("SUPABASE_ANON_KEY", "")
UNKNOWN = "not-a-permitted-credential-for-matrix"
SHARED_SERVICE_CALLERS = ("tg-xo", "command-bus", "human-systems-scheduler")  # same credential; same local scope by design


def call(method, path, credential=None, header="apikey", body=None):
    headers = {}
    if credential:
        if header in ("apikey", "both"):
            headers["apikey"] = credential
        if header in ("authorization", "both"):
            headers["Authorization"] = f"Bearer {credential}"
    payload = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        payload = json.dumps(body)
    conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=20)
    try:
        conn.request(method, path, body=payload, headers=headers)
        return conn.getresponse().status
    except OSError:
        return "conn-error"
    finally:
        conn.close()


CASES = [
    # name, method, path, credential, header, body, expected
    ("service: read in-scope local table", "GET", "/rest/v1/intelligence_events?limit=1", SERVICE, "apikey", None, 200),
    ("service: write in-scope table (empty batch)", "POST", "/rest/v1/intelligence_events", SERVICE, "apikey", [], 201),
    ("service: read out-of-scope local table", "GET", "/rest/v1/captains_daily_briefs?limit=1", SERVICE, "apikey", None, 403),
    ("service: write out-of-scope local table", "POST", "/rest/v1/watchlist_items", SERVICE, "apikey", [], 403),
    ("service: credential as bearer, in-scope read", "GET", "/rest/v1/intelligence_events?limit=1", SERVICE, "authorization", None, 200),
    ("anon: read in-scope local table", "GET", "/rest/v1/intelligence_events?limit=1", ANON, "apikey", None, 200),
    ("anon: write in-scope table refused (read scope)", "POST", "/rest/v1/intelligence_events", ANON, "apikey", [], 403),
    ("anon: write refused via bearer too", "POST", "/rest/v1/intelligence_events", ANON, "authorization", [], 403),
    ("anon: read out-of-scope local table", "GET", "/rest/v1/captains_daily_briefs?limit=1", ANON, "apikey", None, 403),
    ("unknown credential: local name", "GET", "/rest/v1/intelligence_events?limit=1", UNKNOWN, "apikey", None, 401),
    ("no credential: local name", "GET", "/rest/v1/intelligence_events?limit=1", None, "apikey", None, 401),
    ("unlisted route with a valid credential", "GET", "/rest/v1/zz_matrix_unlisted?limit=1", SERVICE, "apikey", None, 404),
    ("unlisted route, no credential", "GET", "/rest/v1/zz_matrix_unlisted?limit=1", None, "apikey", None, 404),
    ("hosted pass-through: service credential, hosted-listed route", "GET", "/rest/v1/alert_sites?limit=1", SERVICE, "apikey", None, "not-refused"),
]


def store_down() -> int:
    """Run while the local store is stopped: an authorised read must fail with 503 and never reach hosted."""
    status = call("GET", "/rest/v1/intelligence_events?limit=1", SERVICE, "apikey")
    ok = status == 503
    print(f"{'PASS' if ok else 'FAIL'} | local store down: authorised read | got {status} | expected 503")
    return 0 if ok else 1


def main() -> int:
    if len(sys.argv) > 2 and sys.argv[2] == "store-down":
        return store_down()
    failures = 0
    for name, method, path, credential, header, body, expected in CASES:
        if credential is None and "no credential" not in name and "unlisted route, no" not in name:
            print(f"SKIP {name}: credential not available in this environment")
            failures += 1
            continue
        status = call(method, path, credential, header, body)
        if expected == "not-refused":
            ok = isinstance(status, int) and status not in (403, 404, 503)   # reached the hosted upstream
        else:
            ok = status == expected
        failures += 0 if ok else 1
        print(f"{'PASS' if ok else 'FAIL'} | {name} | got {status} | expected {expected}")
    print(f"matrix: {len(CASES) - failures}/{len(CASES)} as expected")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
