"""A source restricted by its id is left out of products and AI calls like one restricted by name. Made-up registry."""
from types import SimpleNamespace

import pytest

from intelligence import collection_permissions as permissions

REGISTRY = [SimpleNamespace(source_id="id-a", source_name="Made-up Wire", url=None, rss_url=None, api_endpoint=None),
            SimpleNamespace(source_id="id-b", source_name="Open Source", url=None, rss_url=None, api_endpoint=None)]
ROWS = [{"source_id": "id-a", "raw_title": "t", "raw_summary": "s"},
        {"intelligence_source_registry": {"source_name": "Made-up Wire"}, "raw_title": "t"},
        {"source_name": "Made-up Wire", "raw_title": "t"},
        {"source_id": "id-b", "raw_title": "kept", "raw_summary": "s"}]


@pytest.fixture
def listed(monkeypatch):
    def use(value):
        monkeypatch.setattr(permissions, "_registry", lambda: REGISTRY)
        monkeypatch.setenv(permissions.ENV, value)
        permissions.forget_registry()
    yield use
    permissions.forget_registry()


@pytest.mark.parametrize("value", ["id-a", "Made-up Wire", "id-a=metadata", "id-a,Made-up Wire"])
def test_a_source_without_ai_permission_is_left_out_however_it_is_listed(listed, value):
    listed(value)
    assert [r["raw_title"] for r in permissions.mask_rows([dict(r) for r in ROWS])] == ["kept"]


@pytest.mark.parametrize("value", ["id-a=metadata+ai", "Made-up Wire=metadata+ai"])
def test_headline_ai_permission_keeps_headlines_without_text_however_it_is_listed(listed, value):
    listed(value)
    out = permissions.mask_rows([dict(r) for r in ROWS])
    assert len(out) == 4 and all(r.get("raw_summary") is None for r in out[:3]) and out[3]["raw_summary"] == "s"


def test_a_name_shared_with_a_barred_source_is_left_out_when_only_the_name_is_known(monkeypatch):
    shared = [SimpleNamespace(source_id=i, source_name="Shared Name", url=None, rss_url=None, api_endpoint=None) for i in ("barred", "open")]
    monkeypatch.setattr(permissions, "_registry", lambda: shared)
    monkeypatch.setenv(permissions.ENV, "barred")
    permissions.forget_registry()
    out = permissions.mask_rows([{"source_name": "Shared Name", "raw_title": "by-name"}, {"source_id": "open", "raw_title": "by-id"},
                                 {"source_id": "barred", "raw_title": "barred"}])
    permissions.forget_registry()
    assert [r["raw_title"] for r in out] == ["by-id"]
