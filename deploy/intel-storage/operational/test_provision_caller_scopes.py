#!/usr/bin/env python3
"""Fail-closed provisioning of the caller map (provision_caller_scopes.py). Uses synthetic values only. Run: python3 -B test_provision_caller_scopes.py"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROVISION = HERE / "provision_caller_scopes.py"
LOCAL_NAMES = HERE / "local_names.txt"
TABLES = ["intelligence_events"]


def run(definition: dict, env_extra: dict, drop_env=()):
    tmp = Path(tempfile.mkdtemp())
    d = tmp / "def.json"
    d.write_text(json.dumps(definition))
    target = tmp / "caller-scopes.json"
    env = {k: v for k, v in os.environ.items() if k not in drop_env}
    env.update(env_extra)
    env["ROUTER_TABLES"] = str(LOCAL_NAMES)
    env["ROUTER_GROUP"] = os.environ.get("USER", "root")   # group change is a no-op for the test user's own group
    proc = subprocess.run([sys.executable, "-I", str(PROVISION), str(d), str(target), "tjrhq-test-router.service"],
                          env=env, capture_output=True, text=True, check=False)
    return proc.returncode, (json.loads(target.read_text()) if target.exists() else None), proc


DEF = {"callers": [
    {"name": "svc", "env": "T_SERVICE", "role": "intel_app", "tables": TABLES},
    {"name": "anon", "env": "T_ANON", "role": "intel_read", "tables": TABLES},
]}


class Provision(unittest.TestCase):
    def test_both_callers_written_digest_keyed_no_raw_values(self):
        code, data, proc = run(DEF, {"T_SERVICE": "synthetic-service-value", "T_ANON": "synthetic-anon-value"})
        self.assertEqual(code, 0, proc.stderr)
        self.assertEqual(len(data), 2)
        self.assertNotIn("synthetic-service-value", json.dumps(data))
        self.assertNotIn("synthetic-service-value", proc.stdout + proc.stderr)

    def test_missing_variable_omits_only_that_caller_and_fails_the_run(self):
        code, data, proc = run(DEF, {"T_SERVICE": "synthetic-service-value"}, drop_env=("T_ANON",))
        self.assertEqual(code, 1)
        self.assertEqual([v["name"] for v in data.values()], ["svc"])
        self.assertIn("omitted (variable absent): anon", proc.stdout)

    def test_two_callers_with_one_credential_are_refused_fail_closed(self):
        code, data, _proc = run(DEF, {"T_SERVICE": "same", "T_ANON": "same"})
        self.assertEqual(code, 1)
        self.assertEqual(data, {})

    def test_invalid_definition_writes_empty_map(self):
        bad = {"callers": [{"name": "x", "env": "T_SERVICE", "role": "service_role", "tables": TABLES}]}
        code, data, _proc = run(bad, {"T_SERVICE": "synthetic"})
        self.assertEqual(code, 1)
        self.assertEqual(data, {})


if __name__ == "__main__":
    unittest.main(verbosity=1)
