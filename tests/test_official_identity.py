"""PDB_P3_OFFICIAL_IDENTITY: official publishers are recognised by who they are (web domain, whole registered name)."""
import pytest

from intelligence import weekly_evidence as we
from intelligence.commissioning import tradecraft

LAW, CISC = "Federal Register of Legislation", "CISC — Critical Infrastructure Security Centre"


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv(we.IDENTITY_FLAG, "1")


@pytest.mark.parametrize("name,url", [(LAW, ""), (CISC, ""), (LAW, "https://www.legislation.gov.au/F2026L00001")])
def test_off_by_default_nothing_changes(monkeypatch, name, url):
    monkeypatch.delenv(we.IDENTITY_FLAG, raising=False)
    assert we.source_kind(name, url) == we.UNKNOWN
    assert we.source_kind("APRA Media Releases", "https://apra-news.example/x") == we.PRIMARY


@pytest.mark.parametrize("name,url", [
    (LAW, ""), (CISC, ""), ("Cyber and Infrastructure Security Centre", ""),
    (LAW, "https://www.legislation.gov.au/F2026L00001"), (CISC, "https://www.cisc.gov.au/news"),
    ("Unlisted Invented Office", "https://invented.gov.au/notice"), ("APRA Media Releases", "https://www.apra.gov.au/x"),
    ("AEMO NEMweb Market Notices", "https://www.nemweb.com.au/x"), ("Cisco Security Advisories", "https://tools.cisco.com/x"),
])
def test_official_by_identity(on, name, url):
    assert we.source_kind(name, url) == we.PRIMARY


@pytest.mark.parametrize("name,url", [
    ("Federal Register of Legislation Watch", ""), ("The Legislation Register Blog", ""), ("CISC Insider", ""),
    (LAW, "https://legislation-gov.example/x"), (LAW, "https://www.legislation.gov.au.invented.example/x"),
    (CISC, "https://www.cisc.gov.au@invented.example/x"), ("APRA Media Releases", "https://news.google.com/rss/articles/x"),
    ("Unlisted Invented Office", "https://invented.com.au/notice"), ("Invented Digest", "https://pubmed.ncbi.nlm.nih.gov/1"),
    ("Invented Blog", "https://tools.cisco.com/x"),
])
def test_lookalikes_and_other_addresses_are_not_official(on, name, url):
    assert we.source_kind(name, url) != we.PRIMARY


def test_aggregators_and_registries_stay_what_they_are(on):
    assert we.source_kind("Google News - APRA/ASIC", "https://www.apra.gov.au/x") == we.AGGREGATOR
    assert we.source_kind("ClinicalTrials.gov", "https://clinicaltrials.gov/study/x") == we.REGISTRY


def test_tradecraft_reads_a_stored_register_source_as_official(monkeypatch):
    record = {"confidence": "low", "evidence": [{"source": LAW, "title": "Invented instrument registered"}]}
    monkeypatch.delenv(we.IDENTITY_FLAG, raising=False)
    assert "no official source" in tradecraft._evidence_check(dict(record))["detail"]
    monkeypatch.setenv(we.IDENTITY_FLAG, "1")
    assert "no official" not in tradecraft._evidence_check({**record, "evidence": [dict(record["evidence"][0])]})["detail"]
