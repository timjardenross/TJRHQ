"""Content separation for the layered shadow (BRIEF_LAYERED_V1). Synthetic incidents only.

Rule (Captain, 2026-12-05): capacity and personal information must not enter intelligence storage or intelligence processing merely
because the layered shadow also serves the audio and operational paths. So capacity-typed and personal-typed events are excluded from
the shadow's incident representation BEFORE any tagging, rendering or persistence. The audio path keeps its input from the remaining
(unrestricted) incidents, and publisher withholding and identifiers are unchanged.
"""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from intelligence.brief import layered_render as lr
from intelligence.brief import layered_shadow as ls

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "deploy" / "intel-storage" / "operational"))
import brief_transfer

NOW = datetime(2026, 12, 5, 6, 0, tzinfo=timezone.utc)
MARK = "SYNTHMARK"
PUBLIC_MARK = "SYNTHPUBLIC"


def _incident(incident_id, event_type, headline, report_id=None):
    return {"incident_id": incident_id, "headline": headline, "event_type": event_type, "priority": "WATCH", "materiality": "medium",
            "last_seen": NOW, "impact_status": "unconfirmed", "evidence_status": "reported", "independent_publishers": 1,
            "provisional": True, "record": {},
            "reports": [{"report_id": report_id or f"r-{incident_id}", "role": "original", "summary": "Synthetic summary.",
                         "source_name": "Synthetic Wire", "url": "https://example.test/a"}]}


def _build(incidents, fields=None):
    ev = SimpleNamespace(incidents=incidents, n_events=len(incidents), generated_at=NOW, window_hours=72, method_version="t")
    return ls.build_from_evidence(ev, text="", ori_brief=None, collection_caveat=None, pirs=[], now=NOW, fields_by_event=fields or {},
                                  registry=None, source_health=None, criticality_enabled=False)


def _shadow_for(event_type: str, headline: str) -> str:
    result, pir_items, meta = _build([_incident("INC-T", event_type, headline)])
    return json.dumps(ls.attach_shadow(None, result, pir_items=pir_items, meta=meta, now=NOW), default=str)


# ── restricted-type boundary (the function that gates every shadow incident) ──────────────────────────────────────────
@pytest.mark.parametrize("etype,domain", [
    ("health", "health"), ("medical", "health"), ("public_health", "health"), ("health.capacity.red", "health"),
    ("capacity", "capacity"), ("capacity_checkin", "capacity"), ("checkin", "capacity"),
    ("personal", "personal"), ("personal_note", "personal"),
    ("wellbeing", "wellbeing"), ("outage", ""), ("cyber_incident", ""), ("recovery", ""), ("", ""), (None, ""),
])
def test_restricted_domain_by_event_type(etype, domain):
    assert ls.restricted_domain(etype) == domain


def test_restricted_domain_reads_the_stored_classifier_type_too():
    assert ls.restricted_domain("outage", "personal") == "personal"
    assert ls.restricted_domain("outage", "telecom_outage") == ""


def test_every_restricted_domain_is_a_shadow_blocked_domain():
    produced = {ls.restricted_domain(t) for t in ("health", "capacity", "personal", "wellbeing")}
    assert produced <= lr.SHADOW_BLOCKED_DOMAINS


# ── capacity- and personal-typed events are excluded from intelligence rows ───────────────────────────────────────────
def test_public_event_reaches_shadow_control():
    assert MARK in _shadow_for("outage", f"{MARK} public outage headline")


def test_health_typed_event_is_excluded():
    assert MARK not in _shadow_for("health", f"{MARK} health advisory")


def test_capacity_typed_event_is_excluded_from_shadow():
    assert MARK not in _shadow_for("capacity", f"{MARK} capacity check-in pain 7/10")


def test_personal_typed_event_is_excluded_from_shadow():
    assert MARK not in _shadow_for("personal", f"{MARK} personal health note")


def test_capacity_typed_by_stored_classifier_is_excluded():
    # the evidence layer types it as an outage; the stored classifier row says capacity
    inc = _incident("INC-C", "outage", f"{MARK} stored classifier says capacity")
    result, pir_items, meta = _build([inc], fields={"r-INC-C": {"event_type": "capacity"}})
    out = json.dumps(ls.attach_shadow(None, result, pir_items=pir_items, meta=meta, now=NOW), default=str)
    assert MARK not in out and "INC-C" not in out and pir_items == []


def test_restricted_incidents_are_never_tagged_or_listed(monkeypatch):
    seen = []
    real = ls.incident_input

    def spy(view, *a, **k):
        seen.append(view["incident_id"] if isinstance(view, dict) else view.incident_id)
        return real(view, *a, **k)

    monkeypatch.setattr(ls, "incident_input", spy)
    _build([_incident("INC-P", "outage", "public"), _incident("INC-K", "capacity", "capacity"), _incident("INC-Q", "personal", "personal")])
    assert seen == ["INC-P"]                                   # restricted views never reach tagging or rendering


def test_meta_counts_exclusions_by_domain_without_content():
    incs = [_incident("INC-1", "outage", "public one"), _incident("INC-2", "capacity", f"{MARK} capacity"),
            _incident("INC-3", "personal", f"{MARK} personal"), _incident("INC-4", "health", f"{MARK} health")]
    _, pir_items, meta = _build(incs)
    assert meta["excluded_by_domain"] == {"capacity": 1, "health": 1, "personal": 1}
    assert meta["excluded_health_domain"] == 3 and meta["incidents_rendered"] == 1 and meta["unaccounted"] == 0
    assert MARK not in json.dumps(meta, default=str)
    assert [p["id"] for p in pir_items] == ["INC-1"]


# ── the audio path still gets its input (from the unrestricted incidents only) ─────────────────────────────────────────
def test_audio_path_gets_input_from_unrestricted_incidents():
    incs = [_incident("INC-A", "outage", f"{PUBLIC_MARK} public outage headline"), _incident("INC-B", "capacity", f"{MARK} capacity note")]
    result, pir_items, meta = _build(incs)
    row = {"id": "r1", "brief_text": "legacy", "health_snapshot": ls.attach_shadow(None, result, pir_items=pir_items, meta=meta, now=NOW)}
    script = ls.audio_text_from_row(row)
    assert script                                               # audio still produced from the stored shadow layers
    assert row["health_snapshot"]["shadow_v1"]["meta"]["incidents_rendered"] == 1   # the public incident is the input
    assert MARK not in script and "INC-B" not in script         # nothing restricted reaches the spoken script


def test_audio_path_still_produces_output_when_only_public_incidents_remain():
    result, _, meta = _build([_incident("INC-A", "outage", f"{PUBLIC_MARK} only public")])
    row = {"health_snapshot": ls.attach_shadow(None, result, meta=meta, now=NOW)}
    assert ls.audio_text_from_row(row)


# ── identifiers kept; publisher lines still withheld at the transfer boundary ─────────────────────────────────────────
def test_incident_identifiers_are_kept_in_the_shadow():
    result, _, meta = _build([_incident("INC-KEEP", "outage", "public")])
    shadow = ls.attach_shadow(None, result, meta=meta, now=NOW)
    assert "INC-KEEP" in json.dumps(shadow, default=str)


PUBLISHER_BRIEF = """MORNING BRIEF synthetic 2026-12-05 06:00
<b>EXECUTIVE ASSESSMENT</b>
• Synthetic sector item alpha. [ref: EV-0501] (id: INT-0501)
• Synthetic wire piece at theguardian.com/example-2 [ref: EV-0502]
<b>KEY JUDGEMENTS</b>
• Synthetic judgement beta. [ref: EV-0503]"""


def test_publisher_line_is_withheld_and_identifiers_kept_at_transfer():
    clean = brief_transfer.sanitise_row({"id": 501, "brief_type": "morning", "brief_date": "2026-12-05", "brief_text": PUBLISHER_BRIEF})[0]
    text = clean["brief_text"]
    assert "theguardian.com" not in text and "[withheld: restricted publisher]" in text
    for token in ("[ref: EV-0501]", "(id: INT-0501)", "[ref: EV-0503]", "Synthetic judgement beta."):
        assert token in text
    assert clean["id"] == 501 and clean["brief_date"] == "2026-12-05"
