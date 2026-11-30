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


def press(words):
    return jd._source_record("", {"event_id": "p1", "source_name": "ABC News", "title": words, "summary": "", "url": ""})


@pytest.mark.parametrize("label", [STATEMENTS, "ACMA Media Releases", "Australian Communications and Media Authority (ACMA)"])
@pytest.mark.parametrize("words", [
    "ACMA said phone carriers must implement revised outage notification rules",
    "Carriers face new duties, according to the Australian Communications and Media Authority",
    "The Australian Communications and Media Authority (ACMA) has announced new emergency call rules",
    "ACMA chair Made Up Person said handsets must change", "Handsets must change, said ACMA", "ACMA's statement sets new duties",
])
def test_reporting_that_relays_acma_adds_no_second_origin(label, words):
    assert jd.confidence_for([record(label), press(words)]) == ("moderate", "1 independent origin(s), official source present")


@pytest.mark.parametrize("words", [
    "Residents said emergency calls failed across the made-up district on Tuesday",
    "ABC testing of made-up handsets shows emergency calls failing",
])
def test_genuine_reporting_still_corroborates(words):
    assert jd.confidence_for([record(STATEMENTS), press(words)]) == ("high", "2 independent origin(s), official source present")


@pytest.mark.parametrize("words", [
    "Revised handset standards were announced by ACMA", "New rules were published by the Australian Communications and Media Authority",
    "A statement from ACMA sets new duties", "ACMA yesterday confirmed the new rules", "ACMA has also warned made-up carriers",
    "ACMA spokesperson Made Up said handsets must change",
])
def test_passive_and_direct_acma_attributions_are_relays(words):
    assert jd.confidence_for([record(STATEMENTS), press(words)])[0] == "moderate"


@pytest.mark.parametrize("words", [
    "ACMA, in a report released Tuesday, said phone carriers must implement revised outage notification rules",
    "ACMA, which regulates phones, said independent tests found failures", "Carriers will have to change, the regulator said",
    "ACMA will require phone carriers to change handsets", "Optus said ACMA had misread its made-up outage figures",
    "Telstra said ACMA is right and carriers must act", "Emergency calls failed in a made-up town, a carrier said; ACMA is investigating",
    "A made-up report, according to ACMA, shows independent tests failing",
    "ACMA chair Made Up said its own tests identified handset failures",
    "After ACMA action Telstra said independent field tests found failures across its own network",
])
def test_unresolved_provenance_adds_no_origin(words):
    assert jd.confidence_for([record(STATEMENTS), press(words)]) == ("moderate", "1 independent origin(s), official source present")


def official(words):
    return jd._source_record("", {"event_id": "o2", "source_name": "APRA Media Releases", "title": "Telecommunications standards update",
                                  "summary": words, "url": ""})


def test_another_official_publisher_relaying_acma_adds_no_origin():
    sources = [record(STATEMENTS), official("ACMA said phone carriers must implement revised outage notification rules.")]
    assert jd.confidence_for(sources) == ("moderate", "1 independent origin(s), official source present")


@pytest.mark.parametrize("words", [
    "The Australian Prudential Regulation Authority has set new continuity expectations.",
    "APRA is consulting on made-up resilience measures of its own.",
])
def test_another_official_publisher_on_its_own_account_still_corroborates(words):
    assert jd.confidence_for([record(STATEMENTS), official(words)])[0] == "high"


@pytest.mark.parametrize("words", [
    "ACMA confirmed emergency call standards will change.", "APRA is consulting alongside ACMA on made-up resilience measures.",
])
def test_an_official_report_naming_acma_has_unresolved_provenance(words):
    assert jd.confidence_for([official(words), record(STATEMENTS)]) == ("moderate", "1 independent origin(s), official source present")
