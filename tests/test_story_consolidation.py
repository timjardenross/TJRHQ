"""Story-level consolidation: each relation has a positive case and a negative case. Synthetic headlines only."""
from intelligence.brief import story_consolidation as sc
from intelligence.brief.story_consolidation import Report


def r(i, title, family="pub-a", summary="", at="2026-12-06T01:00", url="", severity=0):
    return Report(id=i, title=title, summary=summary, family=family, collected_at=at, url=url, severity=severity)


BASE = r("1", "Telco outage cuts emergency calls in Victoria and Tasmania")


def test_duplicate_same_publisher_and_not_duplicate_across_publishers():
    again = r("2", "Telco outage cuts emergency calls in Victoria and Tasmania", at="2026-12-06T02:00")
    assert sc.relate(BASE, again) == sc.DUPLICATE
    other = r("3", "Telco outage cuts emergency calls in Victoria and Tasmania", family="pub-b", at="2026-12-06T02:00")
    assert sc.relate(BASE, other) != sc.DUPLICATE


def test_corroboration_independent_publisher_kept_as_provenance():
    other = r("3", "Emergency calls cut in Victoria and Tasmania by telco outage", family="pub-b", at="2026-12-06T02:00")
    assert sc.relate(BASE, other) == sc.CORROBORATION
    [story] = sc.consolidate([BASE, other])
    assert story.independent_sources == 2 and "2 independent sources" in story.notes()


def test_new_evidence_figures_and_consequences_but_not_rewording():
    more = r("4", "Telco outage cuts emergency calls in Victoria and Tasmania", summary="About 400,000 customers affected",
             at="2026-12-06T05:00")
    assert sc.relate(BASE, more) == sc.NEW_EVIDENCE
    reworded = r("5", "Telco outage cuts emergency calls across Victoria and Tasmania", summary="Calls failed overnight", at="2026-12-06T05:00")
    assert sc.relate(BASE, reworded) == sc.DUPLICATE


def test_escalation_by_wording_or_severity_and_not_without_change():
    wider = r("6", "Telco outage cuts emergency calls in Victoria and Tasmania, now spreading to NSW", at="2026-12-06T06:00")
    assert sc.relate(BASE, wider) == sc.ESCALATION
    graded = r("7", "Telco outage cuts emergency calls in Victoria and Tasmania", severity=3, at="2026-12-06T06:00")
    assert sc.relate(r("1", BASE.title, severity=2), graded) == sc.ESCALATION
    assert sc.relate(r("1", BASE.title, severity=3), r("8", BASE.title, severity=3, at="2026-12-06T06:00")) == sc.DUPLICATE


def test_contradiction_kept_visible_and_not_triggered_when_both_deny():
    denial = r("9", "Telco denies outage cut emergency calls in Victoria and Tasmania", family="pub-c", at="2026-12-06T07:00")
    assert sc.relate(BASE, denial) == sc.CONTRADICTION
    [story] = sc.consolidate([BASE, denial])
    assert "contradictory reporting, not reconciled" in story.notes()
    first_denial = r("10", "Telco denies emergency calls cut in Victoria and Tasmania")
    assert sc.relate(first_denial, r("11", "Telco denies emergency calls cut in Victoria and Tasmania", family="pub-d",
                                     at="2026-12-06T08:00")) == sc.CORROBORATION


def test_distinct_actions_by_the_same_regulator_are_not_merged():
    a = r("12", "ASIC bans former director John Smith from managing companies")
    b = r("13", "ASIC bans financial adviser Jane Doe for five years", at="2026-12-06T02:00")
    assert sc.relate(a, b) == sc.RELATED_DISTINCT
    stories = sc.consolidate([a, b])
    assert len(stories) == 2 and stories[0].related == ["13"]


def test_distinct_incidents_in_the_same_sector_are_not_merged_but_same_incident_is():
    a = r("14", "Optus outage disrupts mobile services in Perth")
    b = r("15", "Telstra outage disrupts NBN services in Brisbane", family="pub-b", at="2026-12-06T02:00")
    assert sc.relate(a, b) in (sc.RELATED_DISTINCT, sc.UNRELATED)
    c = r("16", "Mobile services in Perth disrupted by Optus outage", family="pub-b", at="2026-12-06T02:00")
    assert sc.relate(a, c) == sc.CORROBORATION


def test_unrelated_reports_stay_apart():
    assert sc.relate(BASE, r("17", "Reserve Bank holds cash rate at 3.6 per cent")) == sc.UNRELATED


def test_same_address_is_the_same_development_even_with_a_new_headline():
    a = r("18", "Council warns residents", url="https://x.example/item")
    b = r("19", "Residents told to boil water", url="https://x.example/item", at="2026-12-06T02:00")
    assert sc.relate(a, b) in sc.SAME_DEVELOPMENT


def test_consolidation_keeps_every_report_and_each_relation():
    reports = [BASE, r("3", "Emergency calls cut in Victoria and Tasmania by telco outage", family="pub-b", at="2026-12-06T02:00"),
               r("6", "Telco outage cuts emergency calls in Victoria and Tasmania, now spreading to NSW", at="2026-12-06T06:00"),
               r("17", "Reserve Bank holds cash rate at 3.6 per cent", at="2026-12-06T03:00")]
    stories = sc.consolidate(reports)
    assert sum(len(s.reports) for s in stories) == 4 and len(stories) == 2
    outage = next(s for s in stories if s.lead.id == "1")
    assert outage.relations == [sc.CORROBORATION, sc.ESCALATION]
