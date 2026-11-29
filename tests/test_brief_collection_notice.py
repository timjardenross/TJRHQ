"""A known, standing collection outage must be stated in every collected-evidence brief, so a quiet section is never read as calm."""
import pytest

from intelligence import captains_brief as cb

NOTICE = "CRITICAL COLLECTION DEGRADATION: most sources are paused. Absence of reports is NOT evidence of stability. <not a tag>"


@pytest.fixture
def sent(monkeypatch):
    out = {}
    for name in ("generate_eod_summary", "generate_weekly_report", "generate_knowledge_ops_brief"):
        monkeypatch.setattr(cb, name, lambda *a, **k: "BODY")
    monkeypatch.setattr(cb, "generate_morning_brief", lambda *a, **k: "BODY")
    monkeypatch.setattr(cb, "generate_midday_update", lambda *a, **k: "BODY")
    monkeypatch.setattr(cb, "_morning_gap", lambda: type("G", (), {"lookback_hours": 24})())
    monkeypatch.setattr(cb, "_get_recent_signals", lambda **k: [])
    monkeypatch.setattr(cb, "_get_capacity_today", dict)
    monkeypatch.setattr(cb, "_layered_shadow_health", lambda h, *a: h)
    monkeypatch.setattr(cb, "_record_brief_events", lambda *a: None)
    monkeypatch.setattr(cb, "_email_morning_brief", lambda text: out.__setitem__("email", text))
    monkeypatch.setattr(cb, "_status_or_delivery_enabled", lambda: False)
    monkeypatch.setattr(cb, "_persist_brief", lambda kind, text, **k: out.update(stored=text, caveat=k.get("collection_caveat")))
    monkeypatch.setattr(cb, "_send_telegram", lambda text: out.__setitem__("telegram", text) or True)
    monkeypatch.setattr(cb, "_sb_get", lambda *a, **k: [{"status": "ok"}])
    from intelligence import db_size
    monkeypatch.setattr(db_size, "check_and_warn", lambda: None)
    return out


@pytest.mark.parametrize("kind", ["morning", "eod", "weekly", "midday"])
def test_the_notice_leads_every_evidence_brief(monkeypatch, sent, kind):
    monkeypatch.setenv("BRIEF_COLLECTION_NOTICE", NOTICE)
    assert cb.send_brief(kind, signals=[{"x": 1}]) is True
    for where in ("telegram", "stored"):
        assert sent[where].startswith("⚠️ <b>CRITICAL COLLECTION DEGRADATION")
        assert "NOT evidence of stability" in sent[where] and "&lt;not a tag&gt;" in sent[where]
        assert sent[where].endswith("BODY")


def test_the_morning_email_and_stored_caveat_carry_it(monkeypatch, sent):
    monkeypatch.setenv("BRIEF_COLLECTION_NOTICE", NOTICE)
    cb.send_brief("morning")
    assert "CRITICAL COLLECTION DEGRADATION" in sent["email"] and "CRITICAL COLLECTION DEGRADATION" in sent["caveat"]


def test_the_notice_joins_an_existing_collection_caveat(monkeypatch):
    monkeypatch.setenv("BRIEF_COLLECTION_NOTICE", "Collection degraded.")
    monkeypatch.setattr(cb, "_sb_get", lambda *a, **k: [{"status": "failed"}])
    caveat = cb._collection_coverage_caveat("intelligence_collection")
    assert "reported a failure" in caveat and "Collection degraded" in caveat
    monkeypatch.setattr(cb, "_sb_get", lambda *a, **k: [{"status": "ok"}])
    assert cb._collection_coverage_caveat("intelligence_collection") == "Collection degraded"
    assert cb._collection_coverage_caveat("something_else") is None


@pytest.mark.parametrize("value", [None, "", "   "])
def test_without_a_notice_briefs_are_unchanged(monkeypatch, sent, value):
    monkeypatch.delenv("BRIEF_COLLECTION_NOTICE", raising=False)
    if value is not None:
        monkeypatch.setenv("BRIEF_COLLECTION_NOTICE", value)
    cb.send_brief("eod")
    assert sent["telegram"] == "BODY"
    assert cb._collection_coverage_caveat("intelligence_collection") is None


def test_briefs_not_built_from_collected_evidence_are_left_alone(monkeypatch, sent):
    monkeypatch.setenv("BRIEF_COLLECTION_NOTICE", NOTICE)
    cb.send_brief("knowledge_ops")
    assert sent["telegram"] == "BODY"


def _healthy(monkeypatch, body):
    """Real status computation over a stored row, with delivery stubbed: the recorded status is what the brief row would say."""
    recorded = {}
    monkeypatch.setenv("BRIEF_STATUS_V1", "1")
    monkeypatch.setattr(cb, "_status_or_delivery_enabled", lambda: True)
    for name in ("generate_eod_summary", "generate_weekly_report"):
        monkeypatch.setattr(cb, name, lambda *a, **k: body)
    monkeypatch.setattr(cb, "generate_midday_update", lambda *a, **k: body)
    monkeypatch.setattr(cb, "_persist_brief", lambda kind, text, **k: recorded.update(caveat=k.get("collection_caveat")) or "row-1")
    monkeypatch.setattr(cb, "_patch_brief_row", lambda brief_id, fields: recorded.update(fields))
    monkeypatch.setattr(cb, "_deliver_recorded", lambda *a, **k: recorded.__setitem__("delivered", "recorded") or True)
    monkeypatch.setattr(cb, "_send_telegram", lambda text: recorded.__setitem__("delivered", "plain") or True)
    return recorded


LONG_BODY = "Assessment of the day. " * 40


@pytest.mark.parametrize("record_delivery", ["0", "1"])
@pytest.mark.parametrize("kind", ["midday", "eod", "weekly"])
def test_a_noticed_edition_is_never_recorded_normal(monkeypatch, sent, kind, record_delivery):
    recorded = _healthy(monkeypatch, LONG_BODY)
    monkeypatch.setenv("BRIEF_DELIVERY_RECORD_V1", record_delivery)
    monkeypatch.setenv("BRIEF_COLLECTION_NOTICE", NOTICE)
    assert cb.send_brief(kind, signals=[{"x": 1}]) is True
    assert "CRITICAL COLLECTION DEGRADATION" in recorded["caveat"]
    assert recorded["production_status"] == "DEGRADED" and "collection_caveat" in recorded["production_status_reasons"]
    assert recorded["delivered"] in ("recorded", "plain")


@pytest.mark.parametrize("kind", ["eod", "weekly"])
def test_the_notice_does_not_hide_an_edition_that_is_too_short(monkeypatch, sent, kind):
    recorded = _healthy(monkeypatch, "BODY")
    monkeypatch.delenv("BRIEF_COLLECTION_NOTICE", raising=False)
    cb.send_brief(kind)
    without = [r for r in recorded["production_status_reasons"] if r != "collection_caveat"]
    monkeypatch.setenv("BRIEF_COLLECTION_NOTICE", NOTICE + " More words. " * 60)
    cb.send_brief(kind)
    assert without and [r for r in recorded["production_status_reasons"] if r != "collection_caveat"] == without


def test_without_a_notice_status_is_as_before(monkeypatch, sent):
    recorded = _healthy(monkeypatch, LONG_BODY)
    monkeypatch.delenv("BRIEF_COLLECTION_NOTICE", raising=False)
    cb.send_brief("eod")
    assert recorded["caveat"] is None and recorded["production_status"] == "NORMAL"


def test_a_midday_check_with_nothing_new_still_sends_nothing(monkeypatch, sent):
    monkeypatch.setenv("BRIEF_COLLECTION_NOTICE", NOTICE)
    assert cb.send_brief("midday", signals=[]) is True
    assert "telegram" not in sent and "stored" not in sent
