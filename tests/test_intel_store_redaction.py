"""What the local intelligence copy keeps of free text. SYNTHETIC text only."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "deploy" / "intel-storage" / "operational"))
import redact

BRIEF = """<b>☀️ MORNING BRIEF — Saturday 05 December 2026</b>
<i>Covering yesterday</i>

<b>EXECUTIVE INTELLIGENCE ASSESSMENT</b>
Regulators are consulting.
• Outage reported [Guardian Australia]
• Port closure https://www.theguardian.com/x
• A synthetic headline credited to them - The Guardian
• Capacity markets tightened in two states.

<b>⚡ CAPACITY TODAY</b>
🟡 Capacity <b>Reduced</b> · pain moderate

<b>A HEADING NOBODY CLASSIFIED</b>
private detail

<b>INTELLIGENCE LIMITATIONS</b>
Coverage is partial."""


def test_publisher_lines_and_personal_sections_are_withheld_and_intelligence_stays():
    text, stats = redact.brief_text(BRIEF, "morning")
    for gone in ("Guardian", "theguardian", "credited to them", "Reduced", "pain", "private detail"):
        assert gone not in text, gone
    for kept in ("MORNING BRIEF", "Regulators are consulting.", "Capacity markets tightened", "Coverage is partial."):
        assert kept in text, kept
    assert stats["publisher"] == 3 and stats["personal"] >= 4


def test_a_personal_digest_is_withheld_whole():
    text, stats = redact.brief_text("anything at all\nmore", "weekly_debrief")
    assert text == redact.WITHHELD_PERSONAL and stats["personal"] == 2


def test_a_capacity_line_is_withheld_even_inside_a_public_section():
    text, _ = redact.brief_text("<b>EXECUTIVE ASSESSMENT</b>\nNo check-in yet today — log one via capacitybot", "eod")
    assert "check-in" not in text


def test_a_list_item_keeps_its_identifier_so_the_citation_still_resolves():
    raw = json.dumps({"top_events": [{"event_id": "e1", "title": "x", "source": "Guardian Australia"}, {"event_id": "e2", "title": "kept"}]})
    new, removed = redact.column(raw, True)
    items = json.loads(new)["top_events"]
    assert removed == 1 and items[0] == {"event_id": "e1", "withheld": "restricted publisher"} and items[1]["title"] == "kept"


def test_values_without_the_publisher_are_untouched_byte_for_byte():
    raw = '{"a":  1, "b": "guarding the network"}'
    assert redact.column(raw, True) == (raw, 0)
    assert redact.column("The guardians of the estate met.", False)[1] == 0


def test_the_registry_and_another_publishers_own_words_are_never_altered():
    assert not redact.applies("intelligence_source_registry", "source_name")
    assert not redact.applies("intelligence_events", "raw_title") and not redact.applies("content_signals", "raw_summary")
    assert redact.applies("intelligence_events", "verified_against") and redact.applies("intelligence_briefs", "top_events")


def item(title, summary="", url="https://wire.example/a", **more):
    return {"raw_title": title, "raw_summary": summary, "canonical_url": url, **more}


@pytest.mark.parametrize("row", [
    item("Minister tells the Guardian the review is under way"),                                  # their reporting, naming the publisher
    item("Court rules against the Guardian in defamation case"),                                  # the publisher as the subject
    item("Outage inquiry opens", "The Guardian first raised questions last week."),
])
def test_independent_reporting_and_legitimate_references_are_kept(row):
    assert redact.judge_item("intelligence_events", row) == "reference"


@pytest.mark.parametrize("row", [
    item("Outage hits exchanges - The Guardian"),                                                 # a syndicated headline
    item("Outage hits exchanges", "This article originally appeared in the Guardian."),
    item("Outage hits exchanges | Guardian Australia"),
    item("Anything", source_name="Guardian Australia"),                                           # the registered source itself
    item("Anything", publisher_family="guardian australia"),
    item("Anything", url="https://www.theguardian.com/x"),
    item("Anything", publisher_domain="theguardian.com"),
])
def test_reproduced_or_syndicated_content_is_withheld(row):
    assert redact.judge_item("intelligence_events", row) == "reproduced"


@pytest.mark.parametrize("row", [
    item("Outage: what the Guardian found", url="https://news.google.com/rss/articles/x"),        # whose words is not established
    item("The Guardian on the outage", url=""),
    item("Outage thread", "read it at https://www.theguardian.com/y"),
])
def test_uncertain_provenance_fails_closed(row):
    assert redact.judge_item("intelligence_events", row) == "uncertain"


def test_a_withheld_item_keeps_what_stops_it_being_collected_again():
    row = item("Outage - The Guardian", "text", event_id="e1", dedup_hash="h", suppressed=False, enriched_summary="x")
    out = redact.withhold_item("intelligence_events", row)
    assert out["raw_title"] == redact.WITHHELD_PUBLISHER and out["raw_summary"] is None and out["enriched_summary"] is None
    assert (out["event_id"], out["dedup_hash"], out["canonical_url"], out["suppressed"]) == ("e1", "h", row["canonical_url"], True)


@pytest.mark.parametrize("row", [
    # the same words as another outlet's report: shared statements, quotations and facts say nothing about where an item came from
    item("Exchange outage", "Overnight the regulator said the outage began before dawn and spread across three exchanges within an hour."),
    item("Anything", source_name="Guardian Angel Security", publisher_family="guardian angel security"),
    item("Anything - Trinidad Guardian"),
])
def test_shared_wording_and_other_outlets_are_not_the_publisher(row):
    assert redact.judge_item("intelligence_events", row) is None


def test_a_registered_publisher_source_id_is_enough():
    assert redact.judge_item("intelligence_events", item("Anything", source_id="s9"), frozenset({"s9"})) == "reproduced"


def test_no_text_similarity_mechanism_remains():
    assert not any(hasattr(redact, name) for name in ("fingerprints", "Markers", "RUN", "HEADLINE"))
