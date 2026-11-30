"""ACMA's own publications are an official source and one origin; a label that only mentions ACMA is not ACMA."""
import pytest

from intelligence import judgements as jd
from intelligence import weekly_evidence as we

STATEMENTS = "ACMA explanatory statements (Federal Register of Legislation)"


def record(name, ref="r1", title=""):
    return jd._source_record("", {"event_id": ref, "source_name": name, "title": title, "summary": "", "url": ""})


@pytest.mark.parametrize("name", [STATEMENTS, "ACMA Media Releases", "Australian Communications and Media Authority",
                                  "Australian Communications and Media Authority (ACMA)"])
def test_acma_labels_are_official_and_one_publisher(name):
    assert we.source_kind(name) == we.PRIMARY
    assert we.publisher_family(name) == "acma"


def test_a_single_acma_source_supports_moderate_confidence():
    assert jd.confidence_for([record(STATEMENTS)]) == ("moderate", "1 independent origin(s), official source present")


def test_several_acma_documents_stay_one_origin():
    sources = [record(STATEMENTS, "L1"), record("ACMA Media Releases", "L2"),
               record("Australian Communications and Media Authority", "L3")]
    assert jd.confidence_for(sources) == ("moderate", "1 independent origin(s), official source present")


@pytest.mark.parametrize("name", ["iTnews ACMA coverage", "ACMA-Watch Blog", "ACMA complaints forum", "Acmae Telecom status"])
def test_a_label_that_only_mentions_acma_is_not_official(name):
    assert we.source_kind(name) != we.PRIMARY
    assert we.publisher_family(name) != "acma"


def test_an_aggregator_about_acma_stays_an_aggregator():
    name = "Google News - ACMA"
    assert we.source_kind(name) == we.AGGREGATOR
    assert jd.confidence_for([record(name)])[0] is None
    copy = record(name, "a1", "Emergency call rules change - ACMA")
    assert jd.confidence_for([record(STATEMENTS), copy])[1] == "1 independent origin(s), official source present"
