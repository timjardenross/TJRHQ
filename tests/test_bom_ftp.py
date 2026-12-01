"""BoM warnings from the Bureau's FTP CAP files."""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import patch

import pytest

from core.platform import alert_email
from intelligence.ingestion.emergency_alert_adapters import bom_ftp
from intelligence.ingestion.emergency_alert_adapters.base import DropLedger

NOW = datetime(2026, 11, 30, 7, 0, tzinfo=timezone.utc)


def _cap(headline, area="Test Area", status="Actual", msg="Alert", expires="2026-12-01T00:00:00+00:00", code="NSW_RC001"):
    return f"""<?xml version="1.0"?><alert xmlns="urn:oasis:names:tc:emergency:cap:1.2"><sent>2026-11-30T05:00:00+00:00</sent>
<status>{status}</status><msgType>{msg}</msgType><info><event>Flood</event><urgency>Future</urgency><severity>Minor</severity>
<certainty>Likely</certainty><expires>{expires}</expires><headline>{headline}</headline>
<area><areaDesc>{area}</areaDesc><geocode><valueName>c</valueName><value>{code}</value></geocode></area></info></alert>""".encode()


def test_warning_becomes_an_alert_with_product_level_fields_and_a_list_link():
    [alert] = bom_ftp.parse_files("QLD", {"IDQ20809.cap.xml": _cap("Minor Flood Warning for Test Creek")}, now=NOW)
    assert (alert.source_key, alert.alert_type, alert.severity, alert.cap_severity) == ("bom_qld", "flood", "unknown", "Minor")
    assert alert.location == "Test Area" and alert.issued_at.startswith("2026-11-30T05:00")
    row = {"source_key": "bom_qld", "raw_text": alert.raw_text}
    assert alert_email.bom_product_id(row) == "IDQ20809"
    assert alert_email.official_links(row) == ("https://www.bom.gov.au/australia/warnings", None, "list")


def test_each_state_reads_its_own_products_and_act_comes_from_named_nsw_areas():
    files = {"IDN36001.cap.xml": _cap("Flood Warning A", area="Australian Capital Territory: Molonglo"),
             "IDN36002.cap.xml": _cap("Flood Warning B"), "IDW20001.cap.xml": _cap("Flood Warning C")}
    assert [a.headline for a in bom_ftp.parse_files("ACT", files, now=NOW)] == ["Flood Warning A"]
    assert [a.headline for a in bom_ftp.parse_files("NSW", files, now=NOW)] == ["Flood Warning A", "Flood Warning B"]
    assert [a.headline for a in bom_ftp.parse_files("WA", files, now=NOW)] == ["Flood Warning C"]


def test_cancelled_expired_test_and_marine_messages_are_dropped_and_counted():
    files = {"IDV36001.cap.xml": _cap("Flood Warning", msg="Cancel"),
             "IDV36002.cap.xml": _cap("Flood Warning", expires="2026-11-30T01:00:00+00:00"),
             "IDV36003.cap.xml": _cap("Flood Warning", status="Test"),
             "IDV20600.cap.xml": _cap("Strong Wind Warning for coastal waters", code="VIC_MW001"),
             "IDV36004.cap.xml": b"<not-xml"}
    ledger = DropLedger()
    assert bom_ftp.parse_files("VIC", files, ledger, now=NOW) == []
    assert sum(n for k, n in ledger.counts.items() if k.startswith("excluded_")) == 4
    assert sum(n for k, n in ledger.counts.items() if k.startswith("invalid_")) == 1


def test_a_listing_with_no_products_is_a_broken_feed_not_a_quiet_one():
    with patch.object(bom_ftp.ftplib, "FTP") as ftp:
        ftp.return_value.__enter__.return_value.nlst.return_value = ["README"]
        with pytest.raises(RuntimeError):
            bom_ftp._download()


def test_act_needs_a_named_area_not_a_mention_elsewhere():
    raw = _cap("Flood Warning D").replace(b"<area>", b"<instruction>Follow ACT emergency advice.</instruction><area>")
    assert bom_ftp.parse_files("ACT", {"IDN36003.cap.xml": raw}, now=NOW) == []
    coded = {"IDN36004.cap.xml": _cap("Flood Warning E", code="ACT_PW001")}
    assert len(bom_ftp.parse_files("ACT", coded, now=NOW)) == 1


def test_the_product_code_is_where_the_cross_state_duplicate_check_looks():
    [alert] = bom_ftp.parse_files("NSW", {"IDN36005.cap.xml": _cap("Flood Warning F")}, now=NOW)
    assert "IDN36005" in alert.description


@pytest.mark.parametrize("source,cc_expected", [("bom_nsw", False), ("nsw_rfs", True)])
def test_bom_mail_has_no_second_recipient(source, cc_expected, monkeypatch):
    from intelligence import emergency_alerts as ea

    monkeypatch.setattr(ea, "_EMERGENCY_EMAIL_CC", "second@example.invalid")
    monkeypatch.setenv("EMERGENCY_ALERT_EMAIL_TO_UPDATE", "team@example.invalid")
    with patch.object(ea, "send_email", return_value=True) as send:
        ea._deliver("s", "<p>b</p>", "UPDATE", source)
    assert ("cc" in send.call_args.kwargs) is cc_expected
    assert (send.call_args.kwargs["to"] == "team@example.invalid") is cc_expected


def test_digest_has_no_cc_while_bom_is_collected():
    from intelligence import emergency_alert_summary as eas
    from intelligence.alert_source_controls import blocked_sources

    assert not {k for k in eas.KNOWN_SOURCES if k.startswith("bom_")} <= blocked_sources()


def test_a_bom_tagged_mail_is_personal_even_without_a_source_key(monkeypatch):
    from intelligence import emergency_alerts as ea

    monkeypatch.setattr(ea, "_EMERGENCY_EMAIL_CC", "second@example.invalid")
    with patch.object(ea, "send_email", return_value=True) as send:
        ea._deliver("s", "<p>b</p>", ea.alert_email.BOM_HIGH)
    assert "cc" not in send.call_args.kwargs


def _message(sent, references=None, msg="Alert", headline="Flood Warning G"):
    raw = _cap(headline, area="Australian Capital Territory", msg=msg).replace(
        b"2026-11-30T05:00:00+00:00</sent>", sent.encode() + b"</sent>")
    if references:
        raw = raw.replace(b"</sent>", b"</sent><references>a@b,x," + references.encode() + b"</references>", 1)
    return raw


def _alert_for(raw, state="NSW"):
    return bom_ftp.parse_files(state, {"IDN20001.cap.xml": raw}, now=NOW)[0]


def test_updates_that_name_only_their_predecessor_keep_one_identity():
    t1, t2, t3, t4 = (f"2026-11-30T0{h}:00:00+00:00" for h in (1, 2, 3, 4))
    first = _alert_for(_message(t1))
    second = _alert_for(_message(t2, t1, "Update"))
    third = _alert_for(_message(t3, t2, "Update"))
    assert first.event_key == second.event_key == third.event_key
    assert _alert_for(_message(t4)).event_key != first.event_key  # a new warning reusing the product and words


def test_duplicate_means_same_series_and_headline():
    from intelligence import emergency_alerts as ea

    t1, t2 = "2026-11-30T01:00:00+00:00", "2026-11-30T02:00:00+00:00"

    def row(alert):
        return {"id": "r", "source_key": alert.source_key, "headline": alert.headline, "description": alert.description}

    emailed = row(_alert_for(_message(t1, headline="Moderate Flood Warning")))
    same_in_act = row(_alert_for(_message(t1, headline="Moderate Flood Warning"), "ACT"))
    upgraded = row(_alert_for(_message(t2, t1, "Update", "Major Flood Warning")))
    with patch.object(ea, "supabase_get", return_value=[emailed]):
        assert ea._already_emailed_elsewhere(same_in_act)
        assert not ea._already_emailed_elsewhere(upgraded)
        assert not ea._already_emailed_elsewhere(row(_alert_for(_message("2026-11-30T03:00:00+00:00", headline="Moderate Flood Warning"))))


def test_a_row_without_a_series_is_matched_only_within_a_day():
    from intelligence import emergency_alerts as ea

    asked = []
    with patch.object(ea, "supabase_get", side_effect=lambda q: asked.append(q) or []):
        ea._already_emailed_elsewhere({"id": "1", "source_key": "bom_qld", "description": "IDQ20001"})
    assert "emergency_email_sent_at=gte." in asked[0]


def test_digest_lists_every_bom_warning_once_in_official_words():
    from intelligence import emergency_alert_summary as eas

    row = {"headline": "Flood Warning <X>", "location": "River", "issued_at": "2026-11-30T05:00:00+00:00"}
    section = eas._bom_section([{**row, "source_key": "bom_nsw", "jurisdiction": "NSW"},
                                {**row, "source_key": "bom_act", "jurisdiction": "ACT"},
                                {"source_key": "nsw_rfs", "headline": "Fire", "jurisdiction": "NSW"}])
    assert section.count("<li>") == 1 and "ACT, NSW" in section and "Flood Warning &lt;X&gt;" in section
    assert eas._bom_section([]) == ""


def test_a_reworded_update_is_not_reported_as_no_longer_listed():
    from datetime import datetime, timezone

    from intelligence import emergency_alert_summary as eas

    old = {"jurisdiction": "QLD", "headline": "Moderate Flood Warning", "source_key": "bom_qld",
           "emergency_email_lifted_at": "2026-11-30T20:00:00+00:00", "description": "BoM series IDQ20001-20261130T01"}
    live = {"id": "n", "source_key": "bom_qld", "jurisdiction": "QLD", "severity": "unknown", "headline": "Major Flood Warning",
            "description": "x BoM series IDQ20001-20261130T01", "first_seen_at": ""}
    with patch.object(eas, "supabase_get", return_value=[old]), patch.object(eas, "_load_snapshot", return_value=None):
        now = datetime(2026, 11, 30, 22, tzinfo=timezone.utc)
        assert "Moderate Flood" in eas._changes_section(None, now, [])
        assert "Moderate Flood" not in eas._changes_section(None, now, [live])


def test_a_reference_to_the_first_message_still_counts_after_a_long_chain():
    stamps = [f"2026-11-30T{5 + n // 60:02d}:{n % 60:02d}:00+00:00" for n in range(43)]
    first = _alert_for(_message(stamps[0]))
    for n in range(1, 42):
        _alert_for(_message(stamps[n], stamps[n - 1], "Update"))
    assert _alert_for(_message(stamps[42], stamps[0], "Update")).event_key == first.event_key


def test_a_returned_duplicate_row_is_settled_not_revisited_every_run():
    from intelligence import emergency_alerts as ea

    row = {"id": "r2", "headline": "Severe Thunderstorm Warning", "alert_type": "storm", "jurisdiction": "ACT", "description": "x"}
    with patch.object(ea, "supabase_get", return_value=[row]), patch.object(ea.alert_silences, "list_active_silences", return_value=[]), \
         patch.object(ea.bom_attention, "attention_level", return_value=ea.bom_attention.HIGH), \
         patch.object(ea, "_already_emailed_elsewhere", return_value=True), patch.object(ea, "_patch_alert") as patched:
        ea._send_bom_attention_emails("bom_act")
    assert patched.call_args.args[1]["emergency_email_lifted_at"] is None
