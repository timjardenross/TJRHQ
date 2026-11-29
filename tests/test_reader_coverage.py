"""Readers that put stored rows into messages, screens or AI work leave out sources without permission. Made-up registry and rows."""
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from intelligence import collection_permissions as permissions

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = [SimpleNamespace(source_id="id-a", source_name="Made-up Wire", url=None, rss_url=None, api_endpoint=None),
            SimpleNamespace(source_id="id-b", source_name="Open Source", url=None, rss_url=None, api_endpoint=None)]
ROWS = [{"source_id": "id-a", "raw_title": "barred", "risk_rating": "HIGH", "title": "barred", "source_name": "Made-up Wire"},
        {"source_id": "id-b", "raw_title": "open", "risk_rating": "HIGH", "title": "open", "source_name": "Open Source"}]


@pytest.fixture(params=["Made-up Wire", "id-a", None])
def setting(request, monkeypatch):
    monkeypatch.setattr(permissions, "_registry", lambda: REGISTRY)
    if request.param:
        monkeypatch.setenv(permissions.ENV, request.param)
    else:
        monkeypatch.delenv(permissions.ENV, raising=False)
    permissions.forget_registry()
    yield ["open"] if request.param else ["barred", "open"]
    permissions.forget_registry()


def test_operating_picture(setting, monkeypatch):
    sys.path.append(str(ROOT / "core/intelligence"))
    import operating_picture as op
    asked = []

    def get(table, query=""):
        asked.append((table, query))
        return [dict(r) for r in ROWS] if table == "intelligence_events" else []

    monkeypatch.setattr(op, "_sb_get", get)
    out = op._build_intelligence_section()
    assert [s["raw_title"] for s in out["signals_24h"]["top_signals"]] == setting and out["signals_24h"]["total"] == len(setting)
    assert any(t == "intelligence_events" and "source_id" in q for t, q in asked)


def test_content_opportunities(setting, monkeypatch):
    from core.content import signal_opportunity_converter as soc
    seen = []
    monkeypatch.setattr(soc, "_get", lambda path: [{"source_name": r["source_name"], "title": r["title"]} for r in ROWS]
                        if path.startswith("content_signals") else seen.append(path) or [])
    monkeypatch.setattr(soc, "_post", lambda *a, **k: pytest.fail("not reached"), raising=False)
    real = permissions.mask_rows
    shown = []
    monkeypatch.setattr(permissions, "mask_rows", lambda rows: shown.append(real(rows)) or [])
    soc.create_opportunities_from_signals(domain="operational")
    assert [r["title"] for r in shown[0]] == setting


def test_vendor_changelog_candidates(setting):
    from scripts.self_improvement.sources import vendor_changelog as vc
    assert [r["raw_title"] for r in vc._permitted([dict(r) for r in ROWS])] == setting


@pytest.mark.parametrize("path", ["telegram-bots/xo/app.py", "scripts/backfill_enrichment.py"])
def test_other_readers_pass_rows_through_the_control(path):
    assert "permissions.mask_rows(" in (ROOT / path).read_text()
