"""command_bus service-health: planned restarts are re-probed, not paged; real failures still page (2026-12-03)."""
import time

import pytest

from core.coordination import command_bus as cb


@pytest.fixture
def probe(monkeypatch, tmp_path):
    monkeypatch.setattr(cb, "_PLANNED_DIR", tmp_path)
    monkeypatch.setattr(cb, "_REPROBE_WAIT_S", 0)
    monkeypatch.setattr(cb.time, "sleep", lambda _s: None)

    def run(states, planned_age=None):
        if planned_age is not None:
            (tmp_path / "tg-xo.service").write_text(str(int(time.time() - planned_age)))
        it = iter(states[1:])
        monkeypatch.setattr(cb, "_systemd_state", lambda _svc: next(it, states[-1]))
        return cb._settled_state("tg-xo.service", states[0])
    return run


def test_transitional_that_recovers_is_not_a_problem(probe):
    assert probe(["deactivating", "activating", "active"]) == ("active", False)


def test_failed_pages_even_inside_grace(probe):
    assert probe(["deactivating", "failed"], planned_age=5) == ("failed", False)


def test_stuck_transitional_without_marker_pages(probe):
    assert probe(["deactivating"] * 5) == ("deactivating", False)


def test_inactive_inside_grace_defers_one_cycle(probe):
    assert probe(["inactive"] * 5, planned_age=5) == ("inactive", True)


def test_inactive_after_grace_pages(probe):
    assert probe(["inactive"] * 5, planned_age=10_000) == ("inactive", False)


def test_active_needs_no_probe(probe):
    assert probe(["active"]) == ("active", False)
