"""Stored brief text carries no capacity sections; delivery text and evidence references are unchanged.

Synthetic text only. The writer strips capacity from the stored copy; publisher withholding is a transfer-side rule (redact.py,
tested in deploy/intel-storage/operational/brief_transfer_test.py), so the writer must keep publisher lines as they are.
"""
import json
from unittest import mock

import intelligence.captains_brief as cb
from intelligence.brief import layered_shadow as ls

MORNING = """MORNING BRIEF synthetic 2026-01-01 06:00
<b>EXECUTIVE ASSESSMENT</b>
• Synthetic sector item alpha. [ref: EV-0101]
<b>⚡ CAPACITY TODAY</b>
  Capacity Red · pain 7/10 · NS Tired
  <i>checked in 07:00</i>
<b>🛰 PLATFORM HEALTH</b>
  • Synthetic queue delay warning
<b>KEY JUDGEMENTS</b>
• Synthetic judgement gamma. [ref: EV-0102] (id: INT-0007)
• Synthetic wire piece at theguardian.com/example-1 [ref: EV-0103]
🤖 <i>Synthetic footer</i>"""

EOD = """<b>END-OF-DAY SUMMARY synthetic</b>
<b>EXECUTIVE ASSESSMENT</b>
• Synthetic assessment epsilon. [ref: EV-0104]
<b>PERSONAL CAPACITY (separate; not an input to the assessment)</b>
  Synthetic personal line zeta
  <i>Synthetic check-in note</i>
<b>WATCH</b>
• Synthetic watch eta. [ref: EV-0105]"""


class _Resp:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _stored(text, health=None, brief_type="morning"):
    """Run _persist_brief against a fake Supabase and return the payload it would have written."""
    sent = {}

    def fake_urlopen(req, timeout=0):
        sent["payload"] = json.loads(req.data.decode())
        return _Resp()

    with mock.patch.object(cb, "_SUPABASE_URL", "https://example.test"), \
         mock.patch.object(cb, "_SUPABASE_KEY", "k"), \
         mock.patch("urllib.request.urlopen", fake_urlopen):
        cb._persist_brief(brief_type, text, health=health)
    return sent["payload"]


def test_capacity_lines_are_absent_from_stored_text():
    stored = _stored(MORNING)["brief_text"]
    assert "CAPACITY TODAY" not in stored
    assert "Capacity Red" not in stored
    assert "pain 7/10" not in stored
    assert "checked in 07:00" not in stored


def test_personal_capacity_section_is_absent_from_stored_eod():
    stored = _stored(EOD, brief_type="eod")["brief_text"]
    assert "PERSONAL CAPACITY" not in stored
    assert "Synthetic personal line zeta" not in stored
    assert "Synthetic check-in note" not in stored


def test_following_sections_and_footer_survive_the_strip():
    stored = _stored(MORNING)["brief_text"]
    assert "<b>KEY JUDGEMENTS</b>" in stored
    assert "Synthetic judgement gamma." in stored
    assert "🤖 <i>Synthetic footer</i>" in stored


def test_stored_text_is_the_delivered_text_minus_only_the_capacity_sections():
    delivered_lines = MORNING.split("\n")
    stored_lines = cb._without_capacity_sections(MORNING).split("\n")
    removed = [line for line in delivered_lines if line not in stored_lines]
    assert removed == ["<b>⚡ CAPACITY TODAY</b>", "  Capacity Red · pain 7/10 · NS Tired", "  <i>checked in 07:00</i>"]
    assert [line for line in stored_lines if line in delivered_lines] == [line for line in delivered_lines if line not in removed]


def test_delivery_text_is_unchanged_by_the_stored_copy():
    original = MORNING
    _stored(original)
    assert original == MORNING                       # the caller's text is never rewritten in place
    assert "CAPACITY TODAY" in MORNING               # delivery still receives the capacity section
    assert cb._without_capacity_sections("<b>KEY JUDGEMENTS</b>\n• Synthetic only public line.") == "<b>KEY JUDGEMENTS</b>\n• Synthetic only public line."


def test_publisher_line_is_not_altered_by_the_writer():
    # the writer removes capacity only; publisher withholding is the transfer's rule, so the audit copy keeps the line
    stored = _stored(MORNING)["brief_text"]
    assert "• Synthetic wire piece at theguardian.com/example-1 [ref: EV-0103]" in stored


def test_evidence_references_and_identifiers_are_kept():
    stored = _stored(MORNING)["brief_text"]
    for token in ("[ref: EV-0101]", "[ref: EV-0102]", "(id: INT-0007)", "[ref: EV-0103]"):
        assert token in stored


def test_health_snapshot_keeps_only_the_layered_shadow_key():
    health = {"latest_capacity_state": "red", "latest_pain_score": 7,
              ls.SHADOW_KEY: {"kind": "layered_brief", "published": False, "layers": {}}}
    payload = _stored(MORNING, health=health)
    assert payload["health_snapshot"] == {ls.SHADOW_KEY: health[ls.SHADOW_KEY]}


def test_health_snapshot_is_empty_without_a_shadow():
    payload = _stored(MORNING, health={"latest_capacity_state": "red"})
    assert payload["health_snapshot"] == {}
    assert _stored(MORNING, health=None)["health_snapshot"] == {}


def test_stored_key_constant_matches_the_shadow_key():
    assert cb._STORED_HEALTH_KEYS == frozenset({ls.SHADOW_KEY})


def test_text_without_capacity_is_stored_byte_for_byte():
    plain = "MORNING BRIEF synthetic\n<b>KEY JUDGEMENTS</b>\n• Synthetic line. [ref: EV-0200]"
    assert _stored(plain)["brief_text"] == plain
