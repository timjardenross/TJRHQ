"""Carrier outage registers in both published layouts. Made-up rows; no network."""
from datetime import datetime, timezone

import pytest

from intelligence import eod_assessment as ea
from intelligence.classification.classifier import classify
from intelligence.classification.filter import apply_filter
from intelligence.ingestion import outage_registers as reg
from intelligence.ingestion.api_adapter import APIAdapter
from intelligence.models import IntelligenceItem
from tests.test_forward_dates_sources import src

VOCUS, OPTI = "Vocus Historical Outage Register", "OptiComm Outage Register"
COMBINED_HEAD = ["Outage title ", "Reference (Unique identifier)\u200b", "Outage type ", "Start date/Time of outage",
                 "Date/Time of outage resolution", "Total duration of outage", "Affected suburb(s)/towns", "Affected State(s)/Territories",
                 "Affected postcode(s)", "Types of services affected by the outage", "Number of services affected ",
                 "Number of premises supplied with a service", "Carrier", "Cause (high\u2011level)",
                 "Cause (related to a natural event or weather)", "Additional information ", "Date entry first published",
                 "Date entry last rectified"]
SPLIT_HEAD = ["Outage title", "Reference", "Outage type", "Start date of outage", "Start time of outage", "End date of outage",
              "End time of outage", "Duration of outage", "Affected suburb(s)/towns", "Affected State(s)/Territories",
              "Affected postcode(s)", "Types of services affected", "Number of each type of service affected", "Number of premises affected",
              "Carrier or carriage service provider responsible for resolving outage", "Cause (high-level)",
              "Cause (related to a natural event or weather)", "Additional information", "Date entry first published",
              "Date entry last rectified (if relevant)"]
COMBINED = ["Made-up title", "INC1", "SLO", "16:04 AEDT 02/04/2026", "23:09 AEDT 02/04/2026", "7 hours 5 minutes", "Madeville",
            "Victoria", "0000", "HFC", "12", "", "Made-up Carrier", "Truck, with excavator, hit a cable", "No", "",
            "16:28 AEDT 02/04/2026", "00:05 AEDT 03/04/2026"]
SPLIT = ["T", "OTT1", "Major Outage", "07/07/2026", "11:46 AEST", "07/07/2026", "13:00 AEST", "1.23", "MADE; UP", "NT", "0000", "FTTP",
         "10", "11", "Not Applicable", "", "No", "", "07/07/2026", "07/07/2026"]


def csv_bytes(head, *rows):
    quote = lambda r: ",".join('"' + v.replace('"', '""') + '"' for v in r)
    return ("\ufeff" + "\r\n".join(quote(r) for r in [head, *rows]) + "\r\n").encode()


def test_both_layouts_carry_the_facts_as_published_and_are_dated_by_outage_start():
    (v,) = reg.records(VOCUS, csv_bytes(COMBINED_HEAD, COMBINED))
    assert v["title"] == "Vocus outage register INC1: HFC outage in Victoria starting 2026-04-02"
    assert v["published_at"].isoformat() == "2026-04-02T16:04:00+11:00"
    for words in ("7 hours 5 minutes", "Truck, with excavator, hit a cable", "First published: 16:28 AEDT 02/04/2026",
                  "Last rectified: 00:05 AEDT 03/04/2026", "Additional information: not stated", "Made-up Carrier"):
        assert words in v["summary"]
    (o,) = reg.records(OPTI, csv_bytes(SPLIT_HEAD, SPLIT))
    assert o["published_at"].isoformat() == "2026-07-07T11:46:00+10:00" and "Duration as published: 1.23" in o["summary"]
    assert "Cause (high-level): not stated" in o["summary"] and "Resolution: 07/07/2026 13:00 AEST" in o["summary"]


def test_a_correction_keeps_the_reference_address_and_changes_the_content():
    corrected = [*COMBINED[:13], "Corrected cause", *COMBINED[14:17], "09:00 AEDT 10/04/2026"]
    (a,), (b,) = reg.records(VOCUS, csv_bytes(COMBINED_HEAD, COMBINED)), reg.records(VOCUS, csv_bytes(COMBINED_HEAD, corrected))
    assert a["url"] == b["url"] and a["summary"] != b["summary"] and a["published_at"] == b["published_at"]


@pytest.mark.parametrize("raw", [
    b"", b"<html>blocked</html>", csv_bytes(COMBINED_HEAD), csv_bytes(COMBINED_HEAD, COMBINED[:-1]),
    csv_bytes(COMBINED_HEAD[:-1], COMBINED[:-1]), csv_bytes(COMBINED_HEAD, COMBINED, COMBINED),
    csv_bytes(COMBINED_HEAD, [*COMBINED[:3], "last Tuesday", *COMBINED[4:]]), csv_bytes(COMBINED_HEAD, [COMBINED[0], "", *COMBINED[2:]]),
    csv_bytes(COMBINED_HEAD, COMBINED)[:-40],
])
def test_anything_not_read_completely_raises(raw):
    with pytest.raises(ValueError):
        reg.records(VOCUS, raw)


def test_the_vocus_file_is_read_from_the_page_and_only_from_its_published_host():
    page = '<a href="https://ukeiyq.files.cmp.optimizely.com/download/abc">Historical Outage Register 3107026.csv <span>Arrow</span></a>'
    assert reg.vocus_download(page, "https://www.vocus.com.au/x").endswith("/download/abc")
    for bad in ("<p>none</p>", page.replace("ukeiyq.files.cmp.optimizely.com", "elsewhere.example"), page + page.replace("abc", "def")):
        with pytest.raises(ValueError):
            reg.vocus_download(bad, "https://www.vocus.com.au/x")


def test_another_address_is_refused():
    source = src(VOCUS, "api")
    with pytest.raises(RuntimeError, match="unexpected address"):
        APIAdapter(source).collect()


def test_an_old_entry_is_kept_as_evidence_and_never_shown_as_a_new_development():
    now = datetime.now(timezone.utc)
    (r,) = reg.records(VOCUS, csv_bytes(COMBINED_HEAD, COMBINED))
    item = IntelligenceItem(source_id="x", source_name=VOCUS, source_priority=3, source_confidence_weight=0.8, source_category="telecom",
                            raw_title=r["title"], raw_summary=r["summary"], collected_at=now, published_at=r["published_at"],
                            canonical_url=r["url"])
    event = apply_filter([classify(item)])[0]
    assert not event.suppressed and event.geography == "AU"
    row = {"id": "88888888-aaaa", "title": r["title"], "summary": r["summary"], "source": VOCUS, "geography": "AU",
           "collected_at": now.isoformat(), "published_at": r["published_at"].isoformat(), "url": r["url"]}
    sections = ea.assess_morning([row], None, now=now, caveat=None, coverage=[], limitations=[], retained=[], judgements=None,
                                 evening_row=None)
    assert not any("outage register INC1" in line for _, lines in sections for line in lines)


def test_the_collector_reads_the_page_then_the_file_with_the_access_rules(monkeypatch):
    import io

    from intelligence import collection_permissions as permissions

    address = reg.REGISTERS[VOCUS][1]
    page = '<a href="https://ukeiyq.files.cmp.optimizely.com/download/abc">Historical Outage Register 1.csv</a>'
    checked, asked = [], []

    class Reply(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

    def open_restricted(request, _timeout):
        asked.append(request.full_url)
        return Reply(page.encode() if request.full_url == address else csv_bytes(COMBINED_HEAD, COMBINED))

    monkeypatch.setattr(permissions, "_read_robots", lambda url: checked.append(url) or (404, ""))
    monkeypatch.setattr(permissions, "open_restricted", open_restricted)
    source = src(VOCUS, "api")
    source.api_endpoint = address
    (item,) = APIAdapter(source).collect()
    assert asked == [address, "https://ukeiyq.files.cmp.optimizely.com/download/abc"] and checked == asked
    assert item.published_at.month == 4 and item.canonical_url.endswith("#ref-INC1")


def test_each_impact_figure_keeps_the_registers_own_measure():
    per_type = [*SPLIT[:11], "FTTP; FTTC", "154; 13", "294", *SPLIT[14:]]
    (o,) = reg.records(OPTI, csv_bytes(SPLIT_HEAD, per_type))
    assert "Number of each type of service affected: 154; 13. Number of premises affected: 294." in o["summary"]
    (v,) = reg.records(VOCUS, csv_bytes(COMBINED_HEAD, COMBINED))
    assert "Number of services affected: 12. Number of premises supplied with a service: not stated." in v["summary"]
    assert "customer" not in (o["summary"] + v["summary"] + o["title"] + v["title"]).lower()


def test_the_order_of_the_count_columns_does_not_swap_the_measures():
    order = [*range(10), 10, 11, 13, 12, *range(14, 20)]
    (o,) = reg.records(OPTI, csv_bytes([SPLIT_HEAD[i] for i in order], [SPLIT[i] for i in order]))
    assert "Number of each type of service affected: 10. Number of premises affected: 11." in o["summary"]


@pytest.mark.parametrize("head,row,at", [(COMBINED_HEAD, COMBINED, 10), (COMBINED_HEAD, COMBINED, 11), (SPLIT_HEAD, SPLIT, 12),
                                         (SPLIT_HEAD, SPLIT, 13)])
def test_a_register_without_either_measure_raises(head, row, at):
    with pytest.raises(ValueError):
        reg.records(VOCUS, csv_bytes(head[:at] + head[at + 1:], row[:at] + row[at + 1:]))


def test_different_references_never_share_an_address():
    from urllib.parse import unquote

    names = ["R/7", "R 7", "R-7", "R%207", "R#7", "R?7", "r-7"]
    found = reg.records(OPTI, csv_bytes(SPLIT_HEAD, *[[SPLIT[0], name, *SPLIT[2:]] for name in names]))
    addresses = [r["url"] for r in found]
    assert len(set(addresses)) == len(names)
    assert sorted(unquote(a.split("#ref-")[1]) for a in addresses) == sorted(names)
