"""The record-level form of the publisher rule that the Priority 3 readers use."""
import pytest

from intelligence import collection_permissions as p


@pytest.fixture(autouse=True)
def no_setting(monkeypatch):
    monkeypatch.delenv(p.ENV, raising=False)
    monkeypatch.setattr(p, "_registry_memo_get", list)


@pytest.mark.parametrize("record", [
    {"source_name": "Guardian Australia"},
    {"canonical_url": "https://www.theguardian.com/x"},
    {"versions": [{"evidence": "see https://www.theguardian.com/x"}]},
])
def test_publisher_provenance_is_excluded_without_any_setting(record):
    assert p.excluded_record(record)


@pytest.mark.parametrize("record", [
    {"source_name": "Other", "canonical_url": "https://nottheguardian.com/x"},
    {"note": "a regulator answered questions from the Guardian"},
    [],
])
def test_a_bare_mention_or_another_outlet_is_kept(record):
    assert not p.excluded_record(record)
