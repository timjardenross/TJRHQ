from types import SimpleNamespace

import pytest

from intelligence import collection_permissions as p


@pytest.fixture(autouse=True)
def no_setting(monkeypatch):
    monkeypatch.delenv(p.ENV, raising=False)


def test_excluded_by_name_id_or_address_without_any_setting():
    rows = [{"source_name": "Guardian Australia"}, {"intelligence_source_registry": {"source_name": "guardian  australia"}},
            {"canonical_url": "https://www.theguardian.com/x"}, {"source_id": next(iter(p.EXCLUDED_IDS))},
            {"source_name": "Other", "canonical_url": "https://nottheguardian.com/x"}]
    assert p.mask_rows(rows) == rows[-1:]
    assert not p.ai_permitted("Guardian Australia")


def test_never_collected_again_even_if_unpaused():
    source = SimpleNamespace(source_name="Renamed", source_id="x", source_type="rss", rss_url="https://www.theguardian.com/australia-news/rss", api_endpoint=None, url="")
    assert "excluded" in p.refusal(source)


def test_untouched_rows_are_returned_as_they_were():
    rows = [{"source_name": "Other", "canonical_url": "https://example.org/a"}]
    assert p.mask_rows(rows) is rows
