"""The stored brief text: personal-typed lines removed and restricted-publisher lines withheld, under any heading; identifiers kept.

Synthetic data only: every name, reference and figure below is invented. The audio path reads the layered shadow, not this text, so it
must still produce its script when the stored text has withheld lines.
"""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import intelligence.captains_brief as cb
from intelligence.brief import layered_render as lr
from intelligence.brief import layered_shadow as ls
from intelligence.brief import stored_withhold as sw

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "deploy" / "intel-storage" / "operational"))
import redact  # the transfer-side rules; the stored copy must apply the same ones

PLACEHOLDER = "[withheld: restricted publisher]"

MORNING = """MORNING BRIEF synthetic 2026-12-05 06:00
<b>EXECUTIVE ASSESSMENT</b>
• Synthetic sector item alpha. [ref: EV-0901] 2026-12-05 06:00
<b>KEY JUDGEMENTS</b>
• Synthetic judgement beta. [ref: EV-0902] (id: INT-0901)
  pain: synthetic personal line gamma
• Synthetic official said to the Guardian that the regulator will consult. [ref: EV-0903]
• Synthetic wire piece at theguardian.com/example-2 [ref: EV-0904]
• Synthetic item. Source: The Guardian [ref: EV-0905]
• Synthetic item originally published by the Guardian. [ref: EV-0906]
• © 2026 Guardian News & Media. Synthetic credit line [ref: EV-0907]
<b>⚡ CAPACITY TODAY</b>
  Capacity Red · NS Tired
  <i>checked in 07:00</i>
<b>WATCH</b>
• Synthetic watch delta. [ref: EV-0908]
  Synthetic recovery pulse: synthetic note under an unrelated heading
  no check-in yet for today
🤖 <i>Synthetic footer</i>"""


class _Resp:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _persisted(text, health=None, brief_type="morning"):
    sent = {}

    def fake_urlopen(req, timeout=0):
        sent["payload"] = json.loads(req.data.decode())
        return _Resp()

    with mock.patch.object(cb, "_SUPABASE_URL", "https://example.test"), \
         mock.patch.object(cb, "_SUPABASE_KEY", "k"), \
         mock.patch("urllib.request.urlopen", fake_urlopen):
        cb._persist_brief(brief_type, text, health=health)
    return sent["payload"]


def test_personal_line_under_an_unrelated_heading_is_removed():
    stored = sw.stored_text(MORNING)
    assert "synthetic personal line gamma" not in stored
    assert "pain: synthetic" not in stored
    assert "Synthetic recovery pulse" not in stored
    assert "no check-in yet" not in stored
    assert "<b>KEY JUDGEMENTS</b>" in stored                 # the heading itself stays


def test_personal_line_is_removed_from_the_persisted_row():
    stored = _persisted(MORNING)["brief_text"]
    assert "pain: synthetic" not in stored
    assert "no check-in yet" not in stored


def test_personal_patterns_match_the_transfer_rule():
    assert sw.PERSONAL_LINE.pattern == redact.PERSONAL_LINE.pattern
    for line in ("capacitybot status", "no check-in yet", "pain: x", "Recovery Pulse: x", "executive function: x",
                 "regulation: x", "capacity <b>Red</b>"):
        assert sw.personal_hit(line) and redact.PERSONAL_LINE.search(line)


def test_publisher_credit_and_address_lines_are_withheld():
    stored = sw.stored_text(MORNING)
    for credit in ("theguardian.com/example-2", "Source: The Guardian", "originally published by the Guardian",
                   "© 2026 Guardian News & Media"):
        assert credit not in stored
    assert stored.count(PLACEHOLDER) == 4
    assert "• " + PLACEHOLDER + " [ref: EV-0904]" in stored


def test_publisher_reference_by_another_party_is_kept_as_reference():
    stored = sw.stored_text(MORNING)
    assert "• Synthetic official said to the Guardian that the regulator will consult. [ref: EV-0903]" in stored


def test_normal_intelligence_line_is_kept():
    line = "• Synthetic sector item alpha. [ref: EV-0901] 2026-12-05 06:00"
    assert sw.stored_text(line) == line
    assert sw.stored_text(MORNING).count("• Synthetic sector item alpha. [ref: EV-0901] 2026-12-05 06:00") == 1


def test_withheld_line_keeps_identifiers_timestamps_and_references():
    stored = sw.stored_text("• Synthetic wire piece at theguardian.com/example-3 [ref: EV-0910] (id: INT-0910) 2026-12-05 06:15")
    assert stored == f"• {PLACEHOLDER} [ref: EV-0910] (id: INT-0910) 2026-12-05 06:15"
    assert "theguardian" not in stored


def test_capacity_heading_block_is_still_removed():
    stored = sw.stored_text(cb._without_capacity_sections(MORNING))
    assert "CAPACITY TODAY" not in stored and "Capacity Red" not in stored and "checked in 07:00" not in stored
    stored_row = _persisted(MORNING)["brief_text"]
    assert "CAPACITY TODAY" not in stored_row and "<b>WATCH</b>" in stored_row


def test_identifiers_and_footer_survive_in_persisted_text():
    stored = _persisted(MORNING)["brief_text"]
    for token in ("[ref: EV-0901]", "[ref: EV-0902]", "(id: INT-0901)", "[ref: EV-0908]", "🤖 <i>Synthetic footer</i>"):
        assert token in stored


def test_publisher_rule_matches_the_transfer_rule_line_by_line():
    corpus = [
        "• Synthetic wire piece at theguardian.com/example-2 [ref: EV-1]",
        "Source: The Guardian",
        "Originally published by the Guardian",
        "© 2026 Guardian News & Media",
        "Synthetic item - The Guardian",
        "Synthetic official said to the Guardian",
        "The Guardian reported the synthetic delay [ref: EV-2]",
        "• Synthetic sector item alpha. [ref: EV-3]",
        "Guardian Angel Security synthetic notice",
    ]
    for line in corpus:
        assert sw.publisher_hit(line) == redact.hit(line), line


def test_audio_script_is_still_produced_from_the_shadow_when_stored_text_is_withheld():
    layers = lr.render_layered([], posture=None, coverage={"expected": 3, "completed": 3}, confidence=None, n_events=5)
    shadow = {"kind": "layered_brief", "published": False, "layers": layers}
    health = {ls.SHADOW_KEY: shadow}
    row = {"id": "r1", "brief_text": "legacy", "health_snapshot": _persisted(MORNING, health=health)["health_snapshot"]}
    script = ls.audio_text_from_row(row)
    assert script and script.strip()
    assert "Guardian" not in script and "synthetic personal" not in script
    assert row["health_snapshot"][ls.SHADOW_KEY] == shadow     # the shadow itself is stored unchanged


# ── personal-typed items, identified by the classifier, removed from the stored copy under any heading ─────────────────────
_NOW_T = datetime(2026, 12, 5, 6, 0, tzinfo=timezone.utc)
PROBE_HEAD = "Synthetic probe headline zeta quietly recorded for review"


def _ev(event_type, incident_id="INC-PROBE-1", report_id="rep-probe-0001", headline=PROBE_HEAD):
    inc = {"incident_id": incident_id, "headline": headline, "event_type": event_type, "priority": "WATCH", "materiality": "medium",
           "last_seen": _NOW_T, "impact_status": "unconfirmed", "evidence_status": "reported", "independent_publishers": 1,
           "provisional": True, "record": {}, "reports": [{"report_id": report_id, "role": "original", "summary": "Synthetic.",
           "source_name": "Synthetic Wire", "url": "https://example.test/p"}]}
    return SimpleNamespace(incidents=[inc], n_events=1, generated_at=_NOW_T, window_hours=72, method_version="t")


PROBE_TEXT = (
    "MORNING BRIEF synthetic\n"
    "<b>WATCH</b>\n"
    f"• {PROBE_HEAD} [ref: rep-probe-0001]\n"
    "  Synthetic commentary on the probe item\n"
    "<b>EXECUTIVE ASSESSMENT</b>\n"
    "• Synthetic sector item alpha. [ref: EV-0901]\n"
    "🤖 <i>Synthetic footer</i>"
)


def test_personal_typed_item_is_removed_from_stored_text_under_any_heading():
    tokens = ls.restricted_tokens(_ev("personal"), {})
    assert sw.PERSONAL_LINE.search(PROBE_HEAD) is None        # the regex alone does not see this line
    stored = sw.stored_text(PROBE_TEXT, tokens)
    assert PROBE_HEAD not in stored
    assert "Synthetic commentary on the probe item" not in stored   # indented commentary goes with its item
    assert "<b>WATCH</b>" in stored and "<b>EXECUTIVE ASSESSMENT</b>" in stored
    assert "• Synthetic sector item alpha. [ref: EV-0901]" in stored and "🤖 <i>Synthetic footer</i>" in stored


def test_personal_typed_item_is_removed_from_persisted_row_and_shadow_is_unchanged():
    ev = _ev("personal")
    result, pir_items, meta = ls.build_from_evidence(ev, text="", ori_brief=None, collection_caveat=None, pirs=[], now=_NOW_T,
                                                      fields_by_event={}, registry=None, source_health=None, criticality_enabled=False)
    shadow = ls.attach_shadow(None, result, pir_items=pir_items, meta=meta, now=_NOW_T)
    health = {ls.SHADOW_KEY: shadow[ls.SHADOW_KEY]}
    row = _persisted_with_tokens(PROBE_TEXT, ls.restricted_tokens(ev, {}), health)
    assert PROBE_HEAD not in row["brief_text"]
    assert PROBE_HEAD not in json.dumps(row["health_snapshot"])     # the headline is never stored in the shadow either
    assert row["health_snapshot"][ls.SHADOW_KEY] == shadow[ls.SHADOW_KEY]


def _persisted_with_tokens(text, tokens, health):
    sent = {}

    def fake_urlopen(req, timeout=0):
        sent["payload"] = json.loads(req.data.decode())
        return _Resp()

    with mock.patch.object(cb, "_SUPABASE_URL", "https://example.test"), \
         mock.patch.object(cb, "_SUPABASE_KEY", "k"), \
         mock.patch("urllib.request.urlopen", fake_urlopen):
        cb._persist_brief("morning", text, health=health, withheld_tokens=tokens)
    return sent["payload"]


def test_open_item_is_not_withheld_by_typed_route():
    tokens = ls.restricted_tokens(_ev("outage", incident_id="INC-OPEN-1", report_id="rep-open-0001",
                                       headline="Synthetic outage headline kept in the open record"), {})
    assert tokens == frozenset()
    assert sw.stored_text(PROBE_TEXT, tokens) == PROBE_TEXT


def test_capacity_and_health_typed_items_are_also_token_withheld():
    for etype in ("capacity", "health"):
        tokens = ls.restricted_tokens(_ev(etype), {})
        assert "rep-probe-0001" in tokens and "inc-probe-1" in tokens and PROBE_HEAD.lower() in tokens
        assert PROBE_HEAD not in sw.stored_text(PROBE_TEXT, tokens)


def test_stored_text_without_tokens_keeps_its_previous_behaviour():
    assert sw.stored_text(PROBE_TEXT) == sw.stored_text(PROBE_TEXT, frozenset())
    assert PROBE_HEAD in sw.stored_text(PROBE_TEXT)           # no classifier input: the regex is the only rule
