import importlib.util
from pathlib import Path

SPEC = importlib.util.spec_from_file_location("rcs", Path(__file__).resolve().parents[1] / "deploy/local-intel/recover_content_signals.py")
rcs = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(rcs)


class FakeService:
    def __init__(self):
        self.calls = []
        self.last_counts = {}

    def score_and_persist(self, days=7, apply=True):
        self.calls.append((days, apply))
        self.last_counts = {"written": 2, "already_present": 1, "failed": 0} if apply else {"written": 3}
        return 3


def test_dry_run_is_default_and_writes_nothing():
    svc = FakeService()
    rep = rcs.run(7, False, service=svc)
    assert svc.calls == [(7, False)] and rep["apply"] is False and "dry run" in rep["note"]


def test_apply_reports_counts_without_payloads():
    svc = FakeService()
    rep = rcs.run(7, True, service=svc)
    assert rep["counts"] == {"written": 2, "already_present": 1, "failed": 0}
    assert "title" not in json.dumps(rep).lower() and "summary" not in json.dumps(rep).lower()


import json
