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


def test_resolution_does_not_grant_eligibility_by_default():
    rec = {"id": "C-2", "type": "case_note",
           "evidence": [{"ref": "r1", "source": "Reserve Bank of Australia (RBA)",
                         "url": "https://www.rba.gov.au/media-releases/2026/mr-26-01.html"}]}
    c = ic.classify(rec, restricted=set(), registry=REGISTRY)
    assert c["__entries__"]["evidence"] == [ic.UNCERTAIN] and c["__identities__"]["evidence"] == ["rba-media"]
    assert not c["__disclosable__"]["evidence"]
