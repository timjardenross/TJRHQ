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


@pytest.mark.parametrize("text", ["Acme: reported by Guardian Australia", "Outage lasted a day, according to the Guardian"])
def test_a_derived_finding_sourced_to_the_publisher_fails_closed(text):
    assert p.sourced_to_publisher(text)


@pytest.mark.parametrize("text", ["What did Guardian Australia report about the depot?", "Acme: regulator answered the Guardian",
                                  "Note: compare with Guardian Australia coverage", "Reported by Example Wire"])
def test_a_bare_mention_is_not_sourcing(text):
    assert not p.sourced_to_publisher(text) and not p.excluded_record({"question": text})
