"""The contextual investigation section on made-up cases and reports. No database, network or model."""
import uuid
from datetime import date, timedelta

import pytest

from intelligence import captains_brief as cb
from intelligence import investigation_brief as ib

TODAY = date(2026, 11, 30)
E1, E2, E3 = (str(uuid.UUID(int=n)) for n in (1, 2, 3))
ROWS = {
    E1: {"event_id": E1, "source_id": None, "raw_title": "Made-up Regulator downgrades synthetic facility", "raw_summary": None,
         "canonical_url": "https://regulator.example/a", "published_at": "2026-03-02T00:00:00+00:00", "collected_at": "2026-03-03",
         "intelligence_source_registry": {"source_name": "APRA"}},
    E2: {"event_id": E2, "source_id": None, "raw_title": "Made-up outlet reports a recovery drill", "raw_summary": None,
         "canonical_url": "https://outlet.example/b", "published_at": None, "collected_at": "2026-11-20T00:00:00+00:00",
         "intelligence_source_registry": {"source_name": "Example Outlet"}},
}


def read(table, query):
    return [row for event, row in ROWS.items() if event in query]


def draft(**changes):
    out = {"id": "INV-MADE-UP", "area": "sector", "assessment": "The made-up weakness continues.", "reasoning": "Two reports describe it.",
           "key_assumption": "The rating tracks the weakness.", "uncertainty": "No incident series.",
           "competing_explanation": "Documentation lag only.", "implications": "Further findings are possible.",
           "evidence": [{"ref": "R1", "source": "APRA", "url": "https://regulator.example/a", "event_id": E1}],
           "facts": [{"text": "A downgrade.", "refs": ["R1"], "check": "paragraph 2", "verified_by": "reader"}],
           "indicators": [{"indicator": "Next rating", "threshold": "any change", "check_by": "2026-12-10"}],
           "review_by": "2026-12-20", "change": "new"}
    return {**out, **changes}


@pytest.fixture
def store(tmp_path):
    s = ib.Store(tmp_path)
    ib.open_case(s, "INV-MADE-UP", "long-term", "Is the made-up weakness being fixed?", actor="intel", reason="opened")
    return s


def text(store, today=TODAY, reader=read):
    return "\n".join(ib.section_lines(today, reader, store))


def assessed(store, **changes):
    store.register.add_evidence("INV-MADE-UP", [E1], "supports", actor="intel", reason="the downgrade")
    n = ib.assess(store, draft(**changes), actor="intel", today=TODAY)
    ib.review(store, "INV-MADE-UP", n, facts="pass", reasoning="pass", by="codex")
    return n


def test_a_case_without_a_judgement_still_shows_why_question_hypotheses_and_what_is_wanted(store):
    ib.open_case(store, "INV-MADE-UP", "long-term", "Is the made-up weakness being fixed?", actor="intel", reason="r",
                 explanations=["Change errors."], evidence_wanted="Regulator releases.", review_by="2026-12-06")
    out = text(store)
    for part in ("Is the made-up weakness being fixed?", "No accepted judgement: no assessment recorded; no evidence linked.",
                 "Untested explanation (hypothesis): Change errors.", "Evidence wanted: Regulator releases.", "Review by 2026-12-06.",
                 "History: none held", "(long-term; open)"):
        assert part in out, part


def test_a_register_investigation_with_no_case_record_still_appears(store):
    store.register.open("INV-BARE", "immediate", [], actor="intel", reason="opened")
    out = text(store)
    assert "INV-BARE (immediate; open)" in out and "Question: not recorded" in out and out.index("INV-BARE") < out.index("INV-MADE-UP")


def test_facts_judgement_assumption_alternative_forecast_and_uncertainty_are_labelled(store):
    assessed(store)
    out = text(store)
    for part in ("Last assessed 2026-11-30.", "Assessment (judgement): The made-up weakness continues.",
                 "Reported: A downgrade. (verified by reader; paragraph 2) [APRA]", "Assumes: The rating tracks the weakness.",
                 "Alternative explanation: Documentation lag only.", "Uncertainty: No incident series.",
                 "Implications (forecast, not fact): Further findings are possible.", "Confidence: moderate",
                 "Watch: Next rating; trigger: any change; check by 2026-12-10.", "Evidence review: passed.",
                 "2026-03-02 (supports) Made-up Regulator downgrades synthetic facility [APRA] https://regulator.example/a"):
        assert part in out, part
    assert "Evidence: APRA: https://regulator.example/a" in out and "not held on the platform" not in out


def test_evidence_without_a_platform_record_title_or_summary_is_shown_as_such(store):
    bare = [{"ref": "R1", "source": "APRA", "url": "https://regulator.example/x", "event_id": None}]
    ib.assess(store, draft(evidence=bare, unverified=["An earlier downgrade."]), actor="intel", today=TODAY)
    ib.review(store, "INV-MADE-UP", 1, facts="pass", reasoning="pass", by="codex")
    out = text(store, reader=lambda *_: [])
    assert "Evidence: APRA: https://regulator.example/x (not held on the platform)" in out
    assert "Unverified, not relied on: An earlier downgrade." in out and "Reported: An earlier downgrade" not in out


def test_confidence_is_set_by_code_and_thin_evidence_is_only_a_hypothesis(store):
    thin = [{"ref": "R1", "source": "Example Outlet", "url": "https://outlet.example/b"}]
    ib.assess(store, draft(evidence=thin, confidence="high"), actor="intel", today=TODAY)  # one unofficial origin
    ib.review(store, "INV-MADE-UP", 1, facts="pass", reasoning="pass", by="codex")
    out = text(store)
    assert "Working hypothesis, not a judgement" in out and "Assessment (judgement)" not in out and "high" not in out.split("History")[0]


@pytest.mark.parametrize("facts,why", [(None, "awaits evidence review"), ("fail", "failed evidence review")])
def test_nothing_analytical_is_shown_without_a_passed_review(store, facts, why):
    store.register.add_evidence("INV-MADE-UP", [E1], "supports", actor="intel", reason="r")
    n = ib.assess(store, draft(unverified=["Claim."]), actor="intel", today=TODAY)
    if facts:
        ib.review(store, "INV-MADE-UP", n, facts=facts, reasoning="pass", by="codex")
    out = text(store)
    assert why in out and not any(x in out for x in ("weakness continues", "A downgrade.", "Claim.", "Documentation lag"))


def test_a_new_version_needs_its_own_review_and_history_is_kept(store):
    assessed(store)
    ib.assess(store, draft(change="weakened", change_reason="a partial upgrade", assessment="Easing."), actor="intel", today=TODAY)
    assert "version 2" in text(store) and "weakness continues" not in text(store) and "Easing." not in text(store)
    with pytest.raises(ValueError):
        ib.review(store, "INV-MADE-UP", 1, facts="pass", reasoning="pass", by="codex")
    ib.review(store, "INV-MADE-UP", 2, facts="pass", reasoning="pass", by="codex")
    out = text(store)
    assert "Easing." in out and "Change at this version: weakened: a partial upgrade." in out
    assert "Version history: 1: 2026-11-30 new; 2: 2026-11-30 weakened." in out
    assert [r["assessment"] for r in store.records() if r["type"] == "judgement"] == ["The made-up weakness continues.", "Easing."]


def test_records_written_without_version_or_register_length_follow_the_existing_review_rule(store):
    store.register.add_evidence("INV-MADE-UP", [E1], "supports", actor="intel", reason="r")
    store.assessments.append([{"type": "judgement", **draft(), "run_date": "2026-11-29", "actor": "intel"},
                              {"type": "review", "id": "INV-MADE-UP", "facts": "pass", "reasoning": "pass", "by": "codex"}])
    assert "Assessment (judgement)" in text(store)
    store.assessments.append([{"type": "judgement", **draft(change="unchanged"), "run_date": "2026-11-29"}])
    assert "version 2 of 2026-11-29 awaits evidence review" in text(store)


def test_the_author_cannot_review_and_a_fact_must_cite_evidence(store):
    with pytest.raises(ValueError):
        ib.assess(store, draft(), actor="intel", today=TODAY)                       # the stored report is not linked yet
    store.register.add_evidence("INV-MADE-UP", [E1], "supports", actor="intel", reason="r")
    with pytest.raises(ValueError):
        ib.assess(store, draft(facts=[{"text": "x", "refs": ["R9"]}]), actor="intel", today=TODAY)
    n = ib.assess(store, draft(), actor="intel", today=TODAY)
    with pytest.raises(ValueError):
        ib.review(store, "INV-MADE-UP", n, facts="pass", reasoning="pass", by="Intel")
    with pytest.raises(ValueError):
        ib.assess(store, draft(change="unchanged"), actor="intel", today=TODAY)     # no reason given


def test_later_evidence_passed_dates_and_overdue_review_are_shown(store):
    assessed(store)
    store.register.add_evidence("INV-MADE-UP", [E2], "contradicts", actor="intel", reason="r")
    assert "Since this assessment: 1 report(s) added or reclassified (1 contradicting), not yet assessed." in text(store)
    assert "2026-12-10 (DATE PASSED)" in text(store, today=date(2026, 12, 15))
    late = text(store, today=TODAY + timedelta(days=60))
    assert "No accepted judgement: review date 2026-12-20 has passed." in late and "weakness continues" not in late


def test_a_failed_read_or_damaged_record_is_stated_not_hidden(store, monkeypatch):
    assessed(store)
    monkeypatch.setenv(ib.FLAG, "1")

    def broken(*_):
        raise OSError("down")

    assert "NOT AVAILABLE" in ib.morning_section(TODAY, broken, store)[0]
    with store.assessments.path.open("a") as fh:
        fh.write("{broken\n")
    assert "NOT AVAILABLE" in ib.morning_section(TODAY, read, store)[0]


def test_reading_changes_no_record(store):
    assessed(store)
    before = {p.name: p.read_bytes() for p in store.dir.iterdir()}
    text(store)
    assert {p.name: p.read_bytes() for p in store.dir.iterdir()} == before


def test_off_by_default_the_brief_gains_nothing_and_reads_nothing(monkeypatch):
    monkeypatch.delenv(ib.FLAG, raising=False)
    monkeypatch.setattr(ib, "Store", lambda *a, **k: pytest.fail("read while off"))
    assert ib.morning_section(TODAY, read) is None and cb._investigation_lines() == []


def test_on_the_section_is_escaped_into_the_brief(store, monkeypatch):
    monkeypatch.setenv(ib.FLAG, "1")
    monkeypatch.setenv(ib.DIR_ENV, str(store.dir))
    ib.open_case(store, "INV-TAG", "immediate", "Does <b> & co recover?", actor="intel", reason="opened")
    lines = cb._investigation_lines()
    assert lines[0] == "<b>Investigations</b>" and any("&lt;b&gt; &amp; co" in x for x in lines)


def test_a_stored_report_cannot_be_relabelled_as_official(store):
    store.register.add_evidence("INV-MADE-UP", [E2], "supports", actor="intel", reason="r")
    ib.assess(store, draft(evidence=[{"ref": "R1", "source": "APRA", "url": "https://outlet.example/b", "event_id": E2}]), actor="intel",
              today=TODAY)
    ib.review(store, "INV-MADE-UP", 1, facts="pass", reasoning="pass", by="codex")
    out = text(store)
    assert "Working hypothesis" in out and "[Example Outlet]" in out


@pytest.mark.parametrize("reader", [None, "", "intel"])
def test_a_claim_no_named_reader_verified_is_never_a_fact_nor_support(store, reader):
    store.register.add_evidence("INV-MADE-UP", [E1], "supports", actor="intel", reason="r")
    claim = {"text": "An unread claim.", "refs": ["R1"], "check": "passage located, not read", "verified_by": reader}
    ib.assess(store, draft(facts=[claim]), actor="intel", today=TODAY)
    ib.review(store, "INV-MADE-UP", 1, facts="pass", reasoning="pass", by="codex")
    out = text(store)
    assert "has no fact verified by a named reader" in out
    assert "Reported:" not in out and "weakness continues" not in out


def test_beside_a_verified_fact_an_unread_claim_is_listed_as_needing_verification(store):
    store.register.add_evidence("INV-MADE-UP", [E1], "supports", actor="intel", reason="r")
    facts = draft()["facts"] + [{"text": "An unread claim.", "refs": ["R1"], "check": "not read"}]
    ib.assess(store, draft(facts=facts), actor="intel", today=TODAY)
    ib.review(store, "INV-MADE-UP", 1, facts="pass", reasoning="pass", by="codex")
    out = text(store)
    assert "Needs verification, not relied on: An unread claim. (check: not read)" in out and "Reported: An unread claim" not in out


@pytest.mark.parametrize("record,word", [({"type": "retire"}, "retired"), ({"type": "adjudication", "rejected": True}, "rejected")])
def test_a_retired_or_rejected_judgement_is_not_shown_until_a_new_version(store, record, word):
    assessed(store)
    store.assessments.append([{**record, "id": "INV-MADE-UP"}])
    out = text(store)
    assert f"was {word}" in out and "weakness continues" not in out
    ib.assess(store, draft(change="unchanged", change_reason="re-read", assessment="Restated."), actor="intel", today=TODAY)
    ib.review(store, "INV-MADE-UP", 2, facts="pass", reasoning="pass", by="codex")
    assert "Restated." in text(store)


def test_an_unaccepted_case_names_its_publications_and_what_needs_checking_without_claims(store):
    store.assessments.append([{"type": "case_note", "id": "INV-MADE-UP", "to_verify": ["Which rating changed."],
                               "publications": [{"ref": "R1", "source": "APRA", "url": "https://regulator.example/a"}]}])
    ib.assess(store, draft(evidence=[{"ref": "R1", "source": "APRA", "url": "https://regulator.example/a"}]), actor="intel", today=TODAY)
    ib.assess(store, draft(change="weakened", change_reason="partial", evidence=[{"ref": "R1", "source": "APRA", "url": "https://x.example"}]),
              actor="intel", today=TODAY)
    out = text(store)
    for part in ("Publication, not verified: APRA: https://regulator.example/a", "To verify: Which rating changed.",
                 "Version history: 1: 2026-11-30; 2: 2026-11-30."):
        assert part in out, part
    assert not any(x in out for x in ("weakened", "weakness continues", "A downgrade."))


@pytest.mark.parametrize("author,reviewer", [("intel", "intel"), ("intel", " Intel "), ("intel", None), (None, "codex"), ("", "")])
def test_the_reading_side_requires_a_named_reviewer_other_than_the_named_author(store, author, reviewer):
    store.register.add_evidence("INV-MADE-UP", [E1], "supports", actor="intel", reason="r")
    record = {"type": "judgement", **draft(), "run_date": "2026-11-29", **({"actor": author} if author is not None else {})}
    review = {"type": "review", "id": "INV-MADE-UP", "facts": "pass", "reasoning": "pass", **({"by": reviewer} if reviewer is not None else {})}
    store.assessments.append([record, review])
    out = text(store)
    assert "no review by a named person other than its named author" in out and "Assessment (judgement)" not in out


@pytest.mark.parametrize("gone", [E1, E2])
def test_a_cited_stored_report_that_is_unavailable_or_not_permitted_withholds_the_judgement(store, gone):
    store.register.add_evidence("INV-MADE-UP", [E1, E2], "supports", actor="intel", reason="r")
    evidence = [{"ref": "R1", "source": "APRA", "url": "https://regulator.example/a", "event_id": E1},
                {"ref": "R2", "source": "Withheld Wire", "url": "https://withheld.example/z", "event_id": E2}]
    ib.assess(store, draft(evidence=evidence), actor="intel", today=TODAY)
    ib.review(store, "INV-MADE-UP", 1, facts="pass", reasoning="pass", by="codex")
    out = text(store, reader=lambda *a: [row for row in read(*a) if row["event_id"] != gone])
    assert "is unavailable or not permitted" in out and "Assessment (judgement)" not in out and "Reported:" not in out
    assert evidence[0 if gone == E1 else 1]["url"] not in out and "Publication, not verified:" in out


def test_nothing_is_asserted_about_who_or_what_drafted_a_record(store):
    assessed(store, model_drafted=True)
    out = text(store)
    assert "not model-drafted" not in out and "Analyst-authored" not in out and "not established here" in out


def test_an_unaccepted_version_with_no_publications_list_still_names_its_publications(store):
    ib.assess(store, draft(evidence=[{"ref": "R1", "source": "APRA", "url": "https://regulator.example/a"}]), actor="intel", today=TODAY)
    assert "Publication, not verified: APRA: https://regulator.example/a" in text(store)


def register_row(**changes):
    row = {"ref": "F2026L00001", "url": "https://www.legislation.gov.au/F2026L00001", "title": "Made-up Determination 2026",
           "start": "2026-11-19", "status": "InForce", "affected_by": ["F2026L00002"], "compared_at": "2026-11-29T07:31:52+00:00",
           "method": "exact comparison of register fields; says nothing about content"}
    return {**row, **changes}


def noted(store, rows):
    store.assessments.append([{"type": "case_note", "id": "INV-MADE-UP", "verified_metadata": rows}])
    return text(store)


def test_verified_register_metadata_is_its_own_block_and_never_a_fact_or_support(store):
    out = noted(store, [register_row()])
    assert ib.METADATA_HEADING in out and ("F2026L00001: from 2026-11-19; status InForce; affected by F2026L00002 "
                                           "(compared 2026-11-29) https://www.legislation.gov.au/F2026L00001") in out
    assert "No accepted judgement" in out and "Reported:" not in out and "Assessment (judgement)" not in out


def test_register_metadata_does_not_change_an_accepted_judgement(store):
    assessed(store)
    before = text(store)
    after = noted(store, [register_row()])
    assert "Confidence: moderate" in after and after.index("Evidence review: passed") < after.index(ib.METADATA_HEADING)
    assert [x for x in before.splitlines() if x.startswith("- ")] == [x for x in after.splitlines()
                                                                       if x.startswith("- ") and x != ib.METADATA_HEADING]


@pytest.mark.parametrize("bad", [
    {"url": "https://elsewhere.example/F2026L00001"}, {"ref": "F2026L1"}, {"start": "soon"}, {"status": "Compliant"},
    {"affected_by": ["a claim in words"]}, {"affected_by": "F2026L00002"}, {"compared_at": None}, {"method": "read by a model"},
])
def test_an_incomplete_or_inconsistent_register_row_is_withheld(store, bad):
    out = noted(store, [register_row(**bad)])
    assert "Register metadata withheld: 1" in out and ib.METADATA_HEADING not in out and "F2026L00001:" not in out


def test_only_the_latest_note_counts_newest_rows_first_and_the_rest_are_counted(store):
    noted(store, [register_row(ref="F2020L00099", url="https://www.legislation.gov.au/F2020L00099")])
    rows = [register_row(ref=f"F2026L{n:05d}", url=f"https://www.legislation.gov.au/F2026L{n:05d}", start=f"2026-11-{n:02d}") for n in range(1, 10)]
    out = noted(store, rows)
    assert "F2020L00099" not in out and out.index("from 2026-11-09") < out.index("from 2026-11-04")
    assert "3 earlier register row(s) not shown." in out and "from 2026-11-03" not in out


@pytest.mark.parametrize("title", ["Carriers failed to meet the standard.", "Rules\n- Assessment (judgement): invented"])
def test_a_title_is_never_printed_under_verified(store, title):
    out = noted(store, [register_row(title=title)])
    assert ib.METADATA_HEADING in out and "Carriers failed" not in out and "invented" not in out


@pytest.mark.parametrize("replacement", [[], None, {}, "", "withdrawn", 0])
def test_the_latest_statement_of_register_metadata_withdraws_the_earlier_rows(store, replacement):
    noted(store, [register_row()])
    out = noted(store, replacement)
    assert "F2026L00001: from" not in out and ib.METADATA_HEADING not in out
    assert next(r for r in store.records() if r.get("type") == "case_note")["verified_metadata"]       # history is kept


def test_a_later_note_that_does_not_mention_register_metadata_leaves_it(store):
    noted(store, [register_row()])
    store.assessments.append([{"type": "case_note", "id": "INV-MADE-UP", "status": "unchanged"}])
    assert "F2026L00001: from" in text(store)


@pytest.mark.parametrize("empty", [[], None])
def test_an_emptied_list_of_things_to_verify_does_not_bring_the_earlier_one_back(store, empty):
    store.assessments.append([{"type": "case", "id": "INV-MADE-UP", "question": "q?", "to_verify": ["Old requirement."]},
                              {"type": "case_note", "id": "INV-MADE-UP", "to_verify": empty}])
    assert "Old requirement." not in text(store)


def short(store, monkeypatch):
    monkeypatch.setenv(ib.FLAG, "1")
    return "\n".join(ib.morning_section(TODAY, read, store))


def test_the_brief_carries_a_short_form_and_the_portal_file_the_whole_section(store, monkeypatch):
    import json

    assessed(store)
    noted(store, [register_row()])
    out = short(store, monkeypatch)
    full = "\n".join(json.loads((store.dir / ib.DETAIL_FILE).read_text())["lines"])
    for kept in ("Assessment (judgement): The made-up weakness continues.", "Uncertainty: No incident series.", "Confidence: moderate",
                 "1 reported fact(s)", "1 verified register row(s), identifiers and dates only", ib.SHORT_NOTE):
        assert kept in out, kept
    for detail in ("Reported: A downgrade.", "F2026L00001", "https://regulator.example/a"):
        assert detail not in out and detail in full, detail
    assert len(out) < len(full) and (store.dir / ib.DETAIL_FILE).stat().st_mode & 0o777 == 0o600


def test_the_short_form_never_shows_more_than_the_full_section_allows(store, monkeypatch):
    store.register.add_evidence("INV-MADE-UP", [E1], "supports", actor="intel", reason="r")
    ib.assess(store, draft(unverified=["Claim."]), actor="intel", today=TODAY)
    out = short(store, monkeypatch)
    assert "No accepted judgement: version 1" in out and "awaits evidence review" in out
    assert not any(x in out for x in ("weakness continues", "A downgrade.", "Claim.", "Documentation lag"))


def test_every_line_of_the_short_form_is_a_line_of_the_full_one_or_a_count(store, monkeypatch):
    assessed(store)
    lines = ib.section_lines(TODAY, read, store)
    added = [x for x in ib.short_form(lines) if x not in lines and not x.startswith("- In the portal: ")]
    assert added == [ib.SHORT_NOTE]


def test_a_detail_file_that_cannot_be_written_is_said(store, monkeypatch):
    assessed(store)
    (store.dir / (ib.DETAIL_FILE + ".tmp")).mkdir()
    assert "could NOT be written" in short(store, monkeypatch)


def test_the_short_form_keeps_passed_indicators_and_the_limitation_and_counts_everything_else(store):
    from intelligence import judgements as jd

    store.register.add_evidence("INV-MADE-UP", [E1], "supports", actor="intel", reason="r")
    indicators = [{"indicator": "Missed rating", "threshold": "any", "check_by": "2026-12-01"},
                  {"indicator": "Later rating", "threshold": "any", "check_by": "2026-12-18"}]
    ib.assess(store, draft(indicators=indicators, unverified=["Unread one.", "Unread two."]), actor="intel", today=TODAY)
    ib.review(store, "INV-MADE-UP", 1, facts="pass", reasoning="pass", by="codex")
    ib.open_case(store, "INV-OTHER", "immediate", "q?", actor="intel", reason="r", evidence_wanted="Incident data.")
    rows = [register_row(ref=f"F2026L{n:05d}", url=f"https://www.legislation.gov.au/F2026L{n:05d}") for n in range(1, 13)]
    noted(store, rows)
    out = "\n".join(ib.short_form(ib.section_lines(date(2026, 12, 15), read, store)))
    for part in ("Missed rating; trigger: any; check by 2026-12-01 (DATE PASSED)", "1 further indicator(s) not yet due",
                 "2 unverified claim(s), not relied on", "1 note(s) of evidence wanted", "12 verified register row(s)",
                 jd.SCREENING_LIMITATION):
        assert part in out, part
    assert "Later rating" not in out and "Unread one." not in out and "Incident data." not in out


def test_a_line_the_short_form_does_not_know_is_counted_not_dropped():
    full = [ib.PREAMBLE, "", "INV-X (immediate; open)", "- Question: q?", "- A kind of line added later: detail.", "- Another one.",
            "  - 2 row(s) withheld: incomplete or inconsistent."]
    out = ib.short_form(full)
    assert "- In the portal: 2 further line(s) of analysis or history." in out and "2 row(s) withheld: incomplete or inconsistent." in "\n".join(out)
    assert "detail." not in "\n".join(out)
