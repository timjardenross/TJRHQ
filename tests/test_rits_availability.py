"""RBA settlement availability page. A made-up page in the observed shape; no network."""
from bs4 import BeautifulSoup

from intelligence.classification.classifier import classify
from intelligence.classification.filter import apply_filter
from intelligence.ingestion import forward_dates as fd
from intelligence.models import IntelligenceItem

PAGE = """<div id="content"><table><caption> System Availability: 2026 </caption><thead><tr><th>System</th>
<th>March quarter<br/><span>Per cent</span></th><th>June quarter<br/><span>Per cent</span></th></tr></thead><tbody>
<tr><th scope="row">RITS<sup>(a)</sup></th><td>99.100</td><td>100.000</td></tr>
<tr><th colspan="3">RITS settlement services for:</th></tr>
<tr><th scope="row">– SWIFT<sup>(c)</sup></th><td>99.200</td><td>100.000</td></tr></tbody><tfoot><tr><td><p>Notes: Availability is calculated as
the share of core operating hours without an outage. Availability for recent quarters may be subject to revision.</p>
<p>(a) RITS availability is the average of the component services. (b) Made-up other note.</p></td></tr></tfoot></table>
<section><h2>March Quarter</h2><p>In the March quarter there was an incident that disrupted settlement for 5 hours.</p>
<h2>June Quarter</h2><p>In the June quarter, there were no incidents affecting RITS availability.</p></section></div>"""


def rows(page=PAGE):
    return fd.rits_availability(BeautifulSoup(page, "html.parser"))


def test_one_record_per_quarter_with_figures_statements_and_quarter_end_date():
    march, june = rows()
    assert "99.100% in the March quarter 2026: incident reported" in march["title"]
    assert "no incidents affecting availability reported" in june["title"]
    assert "disrupted settlement for 5 hours" in march["summary"] and "SWIFT 99.200" in march["summary"]
    assert "not publication" in march["summary"] and "CC BY 4.0" in march["summary"] and "(a)" not in march["summary"]
    assert march["published_at"].date().isoformat() == "2026-03-31" and june["url"].endswith("#2026-june")


def test_a_changed_page_yields_nothing():
    assert rows("<p>redesigned</p>") == [] and rows(PAGE.replace("System Availability: 2026", "Something else")) == []
    assert rows(PAGE.replace("March quarter<br/>", "Period one<br/>")) == []


def test_the_records_are_kept_as_evidence_not_suppressed():
    for r in rows():
        item = IntelligenceItem(source_id="x", source_name="RBA RITS System Availability", source_priority=2, source_confidence_weight=0.95,
                                source_category="banking_payments", raw_title=r["title"], raw_summary=r["summary"],
                                collected_at=r["published_at"], published_at=r["published_at"], canonical_url=r["url"])
        event = apply_filter([classify(item)])[0]
        assert not event.suppressed, event.suppression_reason
        assert event.geography == "AU"


def test_the_definitions_travel_with_the_figures_and_are_required():
    march = rows()[0]["summary"]
    assert "core operating hours" in march and "average of the component services" in march and "subject to revision" in march
    assert "Made-up other note" not in march
    assert rows(PAGE.replace("RITS availability is the average", "Changed")) == []


def test_other_wording_is_not_labelled_as_an_incident():
    page = PAGE.replace("In the June quarter, there were no incidents affecting RITS availability.", "RITS operated normally throughout.")
    title = rows(page)[1]["title"]
    assert "incident" not in title and title.endswith("June quarter 2026")
