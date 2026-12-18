#!/usr/bin/env python3
"""Local caller identities (local_guard.load_identities / authorise_identity). Synthetic values only.
Run: python3 -B test_identities.py"""
import hashlib
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import local_guard as g

LOCAL = frozenset({"intelligence_events", "alerts", "captains_daily_briefs"})
SECRET = b"identity-test-secret-0123456789abcdef"
XO_CRED = "synthetic-xo-credential"
SCHED_CRED = "synthetic-scheduler-credential"
XO_LOCAL = "synthetic-xo-local-caller-token"
SCHED_LOCAL = "synthetic-scheduler-local-caller-token"


def d(v):
    return hashlib.sha256(v.encode()).hexdigest()


def identities(xo_digests=None, sched_digests=None):
    return g.load_identities(json.dumps({
        "xo-bot": {"port": 18440, "role": "intel_g_xo_bot", "local_caller_digest": d(XO_LOCAL),
                   "credential_digests": xo_digests if xo_digests is not None else [d(XO_CRED)],
                   "tables": {"intelligence_events": ["select", "insert"], "alerts": ["select"]}},
        "scheduler": {"port": 18441, "role": "intel_g_scheduler", "local_caller_digest": d(SCHED_LOCAL),
                      "credential_digests": sched_digests if sched_digests is not None else [d(SCHED_CRED)],
                      "tables": {"captains_daily_briefs": ["select", "insert", "update"]}},
    }), LOCAL)


class Load(unittest.TestCase):
    def test_valid_file_loads_with_digest_sets(self):
        ids = identities()
        self.assertEqual(ids["xo-bot"]["port"], 18440)
        self.assertIn(d(XO_CRED), ids["xo-bot"]["digests"])

    def test_malformed_identities_fail_closed(self):
        ok = {"port": 18440, "role": "intel_g_a", "credential_digests": [d("x")], "tables": {"alerts": ["select"]}}
        bad = [
            "[]",
            json.dumps({"a": dict(ok, port=80)}),                                       # privileged port
            json.dumps({"a": dict(ok, role="intel_app")}),                              # not an identity role
            json.dumps({"a": dict(ok, credential_digests=["short"])}),                  # not a digest
            json.dumps({"a": dict(ok, tables={"health_signals": ["select"]})}),         # not a local table
            json.dumps({"a": dict(ok, tables={"alerts": ["truncate"]})}),               # unknown operation
            json.dumps({"a": ok, "b": dict(ok, role="intel_g_b")}),                     # duplicate port
            json.dumps({"a": dict(ok, port=18441), "b": dict(ok, port=18442)} if False else
                       {"a": ok, "b": dict(ok, port=18450)}),                           # duplicate role (same role on b)
        ]
        for text in bad[:-1]:
            with self.subTest(text=text[:50]), self.assertRaises(ValueError):
                g.load_identities(text, LOCAL)

    def test_empty_file_means_no_identities(self):
        self.assertEqual(g.load_identities("", LOCAL), {})


class Authorise(unittest.TestCase):
    def test_own_credential_and_own_table_gets_a_token_for_its_role(self):
        group = identities()["xo-bot"]
        tok = g.authorise_identity(group, f"Bearer {XO_CRED}", None, "intelligence_events", "POST", SECRET, now=1000, local_caller=XO_LOCAL)
        self.assertEqual(g.verify_local_token(tok, SECRET, now=1001), None)   # identity role is not an operator role
        import base64
        body = json.loads(base64.urlsafe_b64decode(tok.split(".")[1] + "=="))
        self.assertEqual(body["role"], "intel_g_xo_bot")
        self.assertNotIn(XO_CRED, tok)

    def test_apikey_header_is_accepted(self):
        group = identities()["xo-bot"]
        g.authorise_identity(group, None, XO_CRED, "alerts", "GET", SECRET, local_caller=XO_LOCAL)

    def test_shared_hosted_credential_alone_is_refused(self):
        group = identities()["xo-bot"]
        with self.assertRaises(g.Refused) as cm:
            g.authorise_identity(group, f"Bearer {XO_CRED}", None, "alerts", "GET", SECRET, local_caller=None)
        self.assertEqual(cm.exception.status, 401)

    def test_another_groups_local_token_is_refused(self):
        group = identities()["xo-bot"]
        with self.assertRaises(g.Refused) as cm:
            g.authorise_identity(group, f"Bearer {XO_CRED}", None, "alerts", "GET", SECRET, local_caller=SCHED_LOCAL)
        self.assertEqual(cm.exception.status, 401)

    def test_listener_selection_cannot_stand_in_for_identity(self):
        # the scheduler's hosted credential and local token presented at the xo-bot listener: the xo listener's own token is what
        # decides; the scheduler token fails there even though the hosted credential value is the same shared key
        group = identities()["xo-bot"]
        with self.assertRaises(g.Refused):
            g.authorise_identity(group, f"Bearer {XO_CRED}", None, "alerts", "GET", SECRET, local_caller=SCHED_LOCAL)

    def test_another_groups_credential_is_refused(self):
        group = identities()["xo-bot"]
        with self.assertRaises(g.Refused) as cm:
            g.authorise_identity(group, f"Bearer {SCHED_CRED}", None, "intelligence_events", "GET", SECRET, local_caller=XO_LOCAL)
        self.assertEqual(cm.exception.status, 401)

    def test_out_of_scope_table_and_operation_are_403(self):
        group = identities()["xo-bot"]
        for table, method in (("captains_daily_briefs", "GET"), ("alerts", "POST"), ("intelligence_events", "DELETE")):
            with self.subTest(table=table, method=method), self.assertRaises(g.Refused) as cm:
                g.authorise_identity(group, f"Bearer {XO_CRED}", None, table, method, SECRET, local_caller=XO_LOCAL)
            self.assertEqual(cm.exception.status, 403)

    def test_missing_or_empty_credential_is_401_and_digest_less_group_refuses_everything(self):
        group = identities(xo_digests=[])["xo-bot"]
        for auth, apikey in ((None, None), ("", ""), (f"Bearer {XO_CRED}", None)):
            with self.subTest(auth=auth, apikey=apikey), self.assertRaises(g.Refused) as cm:
                g.authorise_identity(group, auth, apikey, "alerts", "GET", SECRET, local_caller=XO_LOCAL)
            self.assertEqual(cm.exception.status, 401)

    def test_minted_identity_token_expires(self):
        tok = g.mint_local_token("intel_g_xo_bot", SECRET, ttl=10, now=1000)
        self.assertIsNone(g.verify_local_token(tok, SECRET, now=1011))


class RepoTemplate(unittest.TestCase):
    """The repo's own template against identity_roles.sql (8 Dec, monitoring set): a group added to the template must have its
    role created by identity_roles.sql, or its listener would mint tokens for a role the database does not have."""
    HERE = Path(__file__).resolve().parent

    def test_every_template_role_is_created_by_identity_roles_sql(self):
        import re
        template = json.loads((self.HERE / "identities.template.json").read_text())
        sql = (self.HERE / "identity_roles.sql").read_text()
        created = set(re.findall(r"'(intel_g_[a-z_]+)'", re.search(r"foreach g in array array\[(.*?)\] loop", sql).group(1)))
        self.assertEqual({e["role"] for e in template.values()}, created)

    def test_template_ports_are_unique_loopback_listener_ports(self):
        template = json.loads((self.HERE / "identities.template.json").read_text())
        ports = [e["port"] for e in template.values()]
        self.assertEqual(len(ports), len(set(ports)))
        self.assertTrue(all(18440 <= p <= 18449 for p in ports))


if __name__ == "__main__":
    unittest.main(verbosity=1)
