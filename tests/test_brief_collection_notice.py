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
