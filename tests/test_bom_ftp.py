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
