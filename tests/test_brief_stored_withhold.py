"""The stored brief text: personal-typed lines removed and restricted-publisher lines withheld, under any heading; identifiers kept.

Synthetic data only: every name, reference and figure below is invented. The audio path reads the layered shadow, not this text, so it
must still produce its script when the stored text has withheld lines.
"""
import json
import sys
from pathlib import Path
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
