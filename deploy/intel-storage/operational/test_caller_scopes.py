#!/usr/bin/env python3
"""Caller authentication by credential digest (local_guard.authorise_local). Run: python3 -B test_caller_scopes.py"""
import json
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import local_guard as g

LOCAL = frozenset({"intelligence_events", "alerts"})
SECRET = b"caller-scope-test-secret-0123456789abcdef"
UNIT = "unit-credential-for-tests"
READER = "reader-credential-for-tests"


def callers():
    return g.load_caller_scopes(json.dumps({
        g.credential_digest(UNIT): {"name": "unit", "role": "intel_app", "tables": ["intelligence_events"]},
        g.credential_digest(READER): {"name": "reader", "role": "intel_read", "tables": ["intelligence_events"]},
    }), LOCAL)


class Scopes(unittest.TestCase):
    def test_digests_only_are_stored(self):
        c = callers()
        self.assertNotIn(UNIT, json.dumps({k: list(v["tables"]) for k, v in c.items()}))
        self.assertIn(g.credential_digest(UNIT), c)

    def test_malformed_scope_files_fail_closed(self):
        bad = [
            "[]",
            json.dumps({"abc": {"role": "intel_app", "tables": ["alerts"]}}),                       # digest shape
            json.dumps({g.credential_digest("x"): {"role": "service_role", "tables": ["alerts"]}}),  # unknown role
            json.dumps({g.credential_digest("x"): {"role": "intel_app", "tables": []}}),              # empty scope
            json.dumps({g.credential_digest("x"): {"role": "intel_app", "tables": ["health_signals"]}}),  # not local
        ]
        for text in bad:
            with self.subTest(text=text[:40]), self.assertRaises(ValueError):
                g.load_caller_scopes(text, LOCAL)

    def test_empty_file_means_no_credential_callers(self):
        self.assertEqual(g.load_caller_scopes("", LOCAL), {})


class Authorise(unittest.TestCase):
    def test_permitted_writer_gets_a_minted_local_token_not_its_credential(self):
        role, token = g.authorise_local(callers(), SECRET, None, UNIT, "intelligence_events", "POST")
        self.assertEqual(role, "intel_app")
        self.assertEqual(g.verify_local_token(token, SECRET), "intel_app")
        self.assertNotIn(UNIT, token)

    def test_bearer_credential_is_matched_too(self):
        role, _token = g.authorise_local(callers(), SECRET, f"Bearer {UNIT}", None, "intelligence_events", "GET")
        self.assertEqual(role, "intel_app")

    def test_read_scope_cannot_write(self):
        with self.assertRaises(g.Refused) as cm:
            g.authorise_local(callers(), SECRET, None, READER, "intelligence_events", "PATCH")
        self.assertEqual(cm.exception.status, 403)

    def test_table_outside_scope_is_403(self):
        with self.assertRaises(g.Refused) as cm:
            g.authorise_local(callers(), SECRET, None, UNIT, "alerts", "GET")
        self.assertEqual(cm.exception.status, 403)

    def test_unknown_or_missing_credential_is_401(self):
        for presented in (None, "", "unknown-credential"):
            with self.subTest(presented=presented), self.assertRaises(g.Refused) as cm:
                g.authorise_local(callers(), SECRET, None, presented, "intelligence_events", "GET")
            self.assertEqual(cm.exception.status, 401)

    def test_a_valid_local_token_still_works_and_respects_read_role(self):
        import test_local_guard as t  # reuse the token minter used by the existing tests
        tok = t.mint("intel_read")
        with self.assertRaises(g.Refused) as cm:
            g.authorise_local({}, t.SECRET, f"Bearer {tok}", None, "intelligence_events", "POST")
        self.assertEqual(cm.exception.status, 403)
        role, _ = g.authorise_local({}, t.SECRET, f"Bearer {tok}", None, "intelligence_events", "GET")
        self.assertEqual(role, "intel_read")

    def test_minted_token_expires(self):
        tok = g.mint_local_token("intel_app", SECRET, ttl=10, now=1000)
        self.assertIsNone(g.verify_local_token(tok, SECRET, now=1011))
        self.assertEqual(g.verify_local_token(tok, SECRET, now=1005), "intel_app")


if __name__ == "__main__":
    os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")
    unittest.main(verbosity=1)
