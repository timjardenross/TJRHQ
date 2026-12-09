from intelligence import investigation_classification as ic
from intelligence import judgements


def _eligible_source():
    return min(judgements.route.allowlist().values())


def _record(**extra):
    src = _eligible_source()
    base = {"id": "J-1", "type": "judgement", "at": "2026-12-04T00:00:00Z", "version": 2,
            "evidence": [{"ref": "aaa", "source": src, "url": "https://example.gov.au/a"},
                         {"ref": "bbb", "source": "Paywalled Daily", "url": "https://paywalled.example/b"},
                         {"ref": "ccc", "source": "Unknown Blog", "url": "https://blog.example/c"}],
            "facts": [{"text": "regulator issued a standard", "refs": ["aaa"]},
                      {"text": "the merger collapsed after a late night board meeting", "refs": ["bbb"]},
                      {"text": "unattributed claim", "refs": []}],
            "assessment": "Concentration risk rises where a single provider carries settlement.",
            "principal_reading": {"by": "principal", "analysis": "private note"},
            "requirements": ["PIR-1"]}
    return {**base, **extra}


def test_each_content_class_is_distinguished():
    c = ic.classify(_record(), restricted={"Paywalled Daily"})
    assert c["__entries__"]["evidence"] == [ic.ELIGIBLE, ic.RESTRICTED, ic.UNCERTAIN]
    assert c["__entries__"]["facts"] == [ic.ELIGIBLE, ic.RESTRICTED, ic.UNCERTAIN]
    assert c["assessment"] == ic.INDEPENDENT
    assert c["principal_reading"] == ic.PRIVATE and c["requirements"] == ic.PRIVATE
    assert c["id"] == ic.METADATA and c["version"] == ic.METADATA


def test_classification_does_not_authorise_disclosure_of_non_eligible_material():
    c = ic.classify(_record(), restricted={"Paywalled Daily"})
    assert c["__disclosable__"]["assessment"] is True
    assert not c["__disclosable__"]["evidence"] and not c["__disclosable__"]["facts"]
    assert not c["__disclosable__"]["principal_reading"]


def test_reasoning_that_repeats_restricted_wording_fails_closed():
    rec = _record(assessment="We note the merger collapsed after a late night board meeting.")
    c = ic.classify(rec, restricted={"Paywalled Daily"})
    assert c["assessment"] == ic.UNCERTAIN and not c["__disclosable__"]["assessment"]


def test_unknown_fields_and_unsourced_findings_are_uncertain():
    rec = {"id": "C-1", "type": "case_note", "new_field": "anything", "research_findings": [{"claim": "x", "finding": "y"}]}
    c = ic.classify(rec, restricted=set())
    assert c["new_field"] == ic.UNCERTAIN and c["research_findings"] == ic.UNCERTAIN


def test_summary_reports_counts_only():
    s = ic.summary([_record()], restricted={"Paywalled Daily"})
    assert s["records"] == 1 and s["records_with_withheld_content"] == 1
    assert set(s["fields"]) <= set(ic.CLASSES)


REGISTRY = {"rba-media": "https://www.rba.gov.au/media-releases/", "apra-root-1": "https://www.apra.gov.au",
            "apra-root-2": "https://www.apra.gov.au", "apra-news": "https://www.apra.gov.au/news-and-publications"}


def test_label_variants_resolve_only_through_a_verified_registry_url():
    ok = {"source": "Reserve Bank of Australia (RBA)", "url": "https://www.rba.gov.au/media-releases/2026/mr-26-01.html"}
    assert ic.resolve_identity(ok, REGISTRY) == "rba-media"
    assert ic.resolve_identity({**ok, "source": "Reserve Bnk of Australia"}, REGISTRY) is None          # no similarity matching
    assert ic.resolve_identity({**ok, "source": "Some Blog"}, REGISTRY) is None                         # label must name the owner
    assert ic.resolve_identity({**ok, "url": "https://www.rba.gov.au/speeches/x"}, REGISTRY) is None    # no registered path
    assert ic.resolve_identity({**ok, "url": "http://www.rba.gov.au/media-releases/x"}, REGISTRY) is None
    bare = {"source": "APRA", "url": "https://www.apra.gov.au/other/page"}
    assert ic.resolve_identity(bare, REGISTRY) is None                                                  # bare-host registrations ignored
    assert ic.resolve_identity({**bare, "url": "https://www.apra.gov.au/news-and-publications/x"}, REGISTRY) == "apra-news"


RBA = {"ref": "r1", "source": "Reserve Bank of Australia (RBA)", "url": "https://www.rba.gov.au/media-releases/2026/mr-26-01.html"}


def _allow(monkeypatch, names):
    monkeypatch.setattr(judgements.route, "allowlist", lambda *_a, **_k: names)


def test_resolved_identity_is_judged_as_its_canonical_source(monkeypatch):
    _allow(monkeypatch, {"rba-media": "RBA Media Releases"})
    c = ic.classify({"id": "C-2", "type": "case_note", "evidence": [RBA]}, restricted=set(), registry=REGISTRY)
    assert c["__identities__"]["evidence"] == ["rba-media"] and c["__entries__"]["evidence"] == [ic.ELIGIBLE]
    off = ic.classify({"id": "C-2", "type": "case_note", "evidence": [RBA]}, restricted=set(), registry=REGISTRY, accept_resolved=False)
    assert off["__entries__"]["evidence"] == [ic.UNCERTAIN]


def test_resolution_never_overrides_source_or_content_restrictions(monkeypatch):
    _allow(monkeypatch, {"rba-media": "RBA Media Releases"})
    restricted = ic.classify({"id": "C", "type": "case_note", "evidence": [RBA]}, restricted={"RBA Media Releases"}, registry=REGISTRY)
    assert restricted["__entries__"]["evidence"] == [ic.RESTRICTED]
    _allow(monkeypatch, {"other": "Other"})                                       # canonical source not allowlisted
    assert ic.classify({"id": "C", "type": "case_note", "evidence": [RBA]}, restricted=set(),
                       registry=REGISTRY)["__entries__"]["evidence"] == [ic.UNCERTAIN]
    _allow(monkeypatch, {"rba-media": "RBA Media Releases"})
    stored = {**RBA, "store_id": "doc-1"}
    held = {**RBA, "source": "Reserve Bank of Australia (RBA media release; text held in the restricted document store)"}
    for e in (stored, held):
        assert ic.resolve_identity(e, REGISTRY) is None
    monkeypatch.setattr(judgements, "public_source", lambda r: (False, "personal health content"))
    assert ic.classify({"id": "C", "type": "case_note", "evidence": [RBA]}, restricted=set(),
                       registry=REGISTRY)["__entries__"]["evidence"] == [ic.UNCERTAIN]
