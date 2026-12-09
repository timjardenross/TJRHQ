"""
Root pytest conftest.

platform_runtime is a symlink to platform-runtime (added alongside
deploy/phoenix.service — see tools/start-phoenix.sh's comment for why: all
7 configure_tracing() call sites import "platform_runtime", underscore,
while the real directory is "platform-runtime", hyphen). Without this,
pytest walks both the real directory and the symlink and collects every
test under platform-runtime/ twice under two different module paths —
confirmed live: adds one new collection ERROR
(platform_runtime/commands/test_health_event.py, a duplicate of
platform-runtime/commands/test_health_event.py's own pre-existing error)
and roughly doubles the test count for everything else under there.
collect_ignore only affects collection under this directory, not the
import shim itself — platform_runtime stays a real, resolvable import path
for application code.
"""

collect_ignore = ["platform_runtime"]

# Fail closed before anything is collected: no test may reach a live service or a metered provider. See test_isolation.py.
import os as _os
import sys as _sys

_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import pytest

import test_isolation  # noqa: F401


@pytest.fixture
def verified_local_daemon(monkeypatch):
    """E3: a test that needs a working LOCAL Ollama model gets a simulated daemon whose own metadata reports genuine local
    weights (single /api/tags entry, multi-GB, no remote fields; /api/show GGUF). Only the daemon's answers are simulated:
    the real loopback-URL, cloud-name and metadata checks in core.security.local_inference still decide."""
    from core.security import local_inference

    real = local_inference.verified_local

    def fetch(url, body=None, timeout=5.0):
        if url.endswith("/api/tags"):
            name = getattr(fetch, "model", "")
            return {"models": [{"name": name, "model": name, "size": 5_200_000_000}]}
        return {"details": {"format": "gguf"}}

    def verified(base_url, model, **kwargs):
        fetch.model = model
        return real(base_url, model, fetch=fetch)

    monkeypatch.setattr(local_inference, "verified_local", verified)
    yield
