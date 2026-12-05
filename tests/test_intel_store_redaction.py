"""What the local intelligence copy keeps of free text. SYNTHETIC text only."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "deploy" / "intel-storage" / "operational"))
import redact

M = redact.Markers(["A synthetic headline long enough to be matched exactly"])

BRIEF = """<b>☀️ MORNING BRIEF — Saturday 05 December 2026</b>
<i>Covering yesterday</i>

<b>EXECUTIVE INTELLIGENCE ASSESSMENT</b>
Regulators are consulting.
• Outage reported [Guardian Australia]
• Port closure https://www.theguardian.com/x
• A synthetic headline long enough to be matched exactly (07:00)
• Capacity markets tightened in two states.

<b>⚡ CAPACITY TODAY</b>
🟡 Capacity <b>Reduced</b> · pain moderate

<b>A HEADING NOBODY CLASSIFIED</b>
private detail

<b>INTELLIGENCE LIMITATIONS</b>
Coverage is partial."""


def test_publisher_lines_and_personal_sections_are_withheld_and_intelligence_stays():
    text, stats = redact.brief_text(BRIEF, "morning", M)
    for gone in ("Guardian", "theguardian", "synthetic headline", "Reduced", "pain", "private detail"):
        assert gone not in text, gone
    for kept in ("MORNING BRIEF", "Regulators are consulting.", "Capacity markets tightened", "Coverage is partial."):
        assert kept in text, kept
    assert stats["publisher"] == 3 and stats["personal"] >= 4


def test_a_personal_digest_is_withheld_whole():
    text, stats = redact.brief_text("anything at all\nmore", "weekly_debrief", M)
    assert text == redact.WITHHELD_PERSONAL and stats["personal"] == 2


def test_a_capacity_line_is_withheld_even_inside_a_public_section():
    text, _ = redact.brief_text("<b>EXECUTIVE ASSESSMENT</b>\nNo check-in yet today — log one via capacitybot", "eod", M)
    assert "check-in" not in text


def test_a_list_item_keeps_its_identifier_so_the_citation_still_resolves():
    raw = json.dumps({"top_events": [{"event_id": "e1", "title": "x", "source": "Guardian Australia"}, {"event_id": "e2", "title": "kept"}]})
    new, removed = redact.column(raw, True, M)
    items = json.loads(new)["top_events"]
    assert removed == 1 and items[0] == {"event_id": "e1", "withheld": "restricted publisher"} and items[1]["title"] == "kept"


def test_values_without_the_publisher_are_untouched_byte_for_byte():
    raw = '{"a":  1, "b": "guarding the network"}'
    assert redact.column(raw, True, M) == (raw, 0)
    assert redact.column("The guardians of the estate met.", False, M)[1] == 0


def test_the_registry_and_another_publishers_own_words_are_never_altered():
    assert not redact.applies("intelligence_source_registry", "source_name")
    assert not redact.applies("intelligence_events", "raw_title") and not redact.applies("content_signals", "raw_summary")
    assert redact.applies("intelligence_events", "verified_against") and redact.applies("intelligence_briefs", "top_events")
