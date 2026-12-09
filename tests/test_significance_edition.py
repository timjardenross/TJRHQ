"""Significance-led morning edition (EDITION_SIGNIFICANCE_V1): breadth from existing collection, significance over category,
cumulative record distinguished from rule-based lines. Synthetic fixtures only."""
from datetime import date, datetime, timezone

import pytest

from intelligence.brief import significance_edition as se

DOMAINS = {"sources": {"UK Foreign Office": ["world", "geopolitics and security", "official"],
                       "arXiv Cryptography and Security": ["intellectual", "security research", "research"],
                       "APNIC Blog": ["strategic", "internet infrastructure", "specialist"],
                       "Psychology Today — Work": ["intellectual", "behaviour and organisations", "ideas"]},
           "domains": {"geopolitics and security": "State action abroad changes exposure.",
                       "security research": "Research shows which attacks become practical.",
                       "internet infrastructure": "Shared dependencies.", "behaviour and organisations": "Evidence transfers."}}


FULL = (set(), {})
_REAL_CURRENT_RIGHTS = se.current_rights


@pytest.fixture(autouse=True)
def _rights_full_unless_a_test_says_otherwise(monkeypatch):
    """Synthetic fixtures: every source has full rights. Rights tests replace this."""
    monkeypatch.setattr(se, "current_rights", lambda: FULL)


def ev(i, title, source, summary="", at="2026-12-05T10:00:00+00:00"):
    return {"id": f"{i:08d}-0000-0000-0000-000000000000", "title": title, "summary": summary, "source": source, "collected_at": at, "url": f"https://x/{i}"}


def reg(ref, title, decision):
    return se.Candidate(ref=ref, title=title, summary="", source="ASIC", layer="strategic", domain="regulation", kind="official",
                        origin="regulation", consequence=decision, lines=[f"- DECISION: {title} (FACT) [asic#{ref[:8]}]"])


def test_flag_default_off():
    assert not se.enabled({})
    assert se.enabled({se.FLAG: "1"})


def test_unmapped_and_used_sources_are_not_read():
    events = [ev(1, "Minister announces sanctions on shipping network", "UK Foreign Office"),
              ev(2, "Status page incident resolved", "Snowflake Status"),
              ev(3, "Sanctions extended to second network", "UK Foreign Office")]
    out = se.breadth_candidates(events, {events[2]["id"]}, DOMAINS)
    assert [c.ref for c in out] == [events[0]["id"]]


def test_same_development_from_two_sources_is_one_story_with_corroboration():
    events = [ev(1, "New BGP route leak disrupts traffic across Asia region", "APNIC Blog"),
              ev(2, "BGP route leak disrupts traffic across Asia region networks", "UK Foreign Office", at="2026-12-05T11:00:00+00:00")]
    out = se.breadth_candidates(events, set(), DOMAINS)
    assert len(out) == 1 and out[0].independent == 2 and out[0].kind == "official"
    se.assess(out[0])
    assert any(b.startswith(se.CORROBORATED) for b in out[0].basis)


def test_official_warning_abroad_outranks_a_routine_regulatory_release():
    """Significance, not category: a stated consequence beats a non-decision regulatory item."""
    events = [ev(1, "Foreign Secretary announces new sanctions after missile strikes on ports", "UK Foreign Office")]
    routine = reg("a" * 36, "ASIC publishes quarterly market bulletin for December", decision=False)
    sections = se.build(events, set(), regulation=[routine], incidents=[], pirs=[], records=[], today=date(2026, 12, 6), domains=DOMAINS)
    lines = dict(sections)[se.SIGNIFICANCE_HEADING]
    assert lines[0].startswith("- [World · geopolitics and security]")
    assert "stated consequence (sanctions)" in lines[1]
    assert not any("ASIC publishes quarterly" in x for x in lines)        # meets no stated criterion: counted, not listed
    assert "- Not shown, lower significance: 1 strategic." in lines


def test_regulator_decision_keeps_its_consequence():
    decision = reg("b" * 36, "ASIC cancels licence of payments firm", decision=True)
    se.assess(decision)
    assert decision.consequence and se.DECISION in decision.basis


def test_research_is_not_given_consequence_by_attack_wording_but_can_rank_on_learning_and_novelty():
    paper = se.breadth_candidates([ev(1, "We present a novel side-channel attack on post-quantum key exchange", "arXiv Cryptography and Security")],
                                  set(), DOMAINS)[0]
    se.assess(paper)
    assert not paper.consequence
    assert {b.split(" (")[0] for b in paper.basis} >= {se.NOVEL, se.STRATEGIC_INTEREST}


def test_breadth_guarantee_gives_each_layer_a_place_without_displacing_a_consequence():
    cands = []
    for n in range(12):
        c = se.Candidate(ref=f"w{n:02d}", title=f"warning {n}", summary="", source="s", layer="world", domain="geopolitics and security", kind="official")
        c.basis, c.consequence = ["stated consequence (sanctions)"], n < 3
        cands.append(c)
    paper = se.Candidate(ref="p", title="paper", summary="", source="s", layer="intellectual", domain="security research", kind="research")
    paper.basis = ["novel finding (novel)", "touches a strategic interest (quantum)"]
    weak = se.Candidate(ref="q", title="note", summary="", source="s", layer="intellectual", domain="behaviour and organisations", kind="ideas")
    weak.basis = ["transferable learning (trust)"]
    shown, held = se.order(cands + [paper, weak], limit=10)
    refs = [c.ref for c in shown]
    assert "p" in refs and "q" not in refs
    assert {"w00", "w01", "w02"} <= set(refs)
    assert len(shown) == 10 and len(held) == 4


def test_standing_record_is_labelled_and_never_read_from_the_future():
    rows = [{"type": "judgement", "id": "jdg-1", "run_date": "2026-12-03", "first_issued": "2026-12-03", "review_by": "2026-12-20",
             "assessment": "Subsea cable faults in Asia raise routing concentration risk.", "confidence": "moderate",
             "competing_explanation": "Faults are routine maintenance.", "implications": "Latency for Australian traffic.",
             "key_assumption": "Repair ships remain scarce.",
             "indicators": [{"indicator": "Second cable fault reported", "threshold": "within 14 days", "check_by": "2026-12-10"}]},
            {"type": "review", "id": "jdg-1", "facts": "pass", "reasoning": "pass", "at": "2026-12-03"},
            {"type": "judgement", "id": "jdg-2", "run_date": "2026-12-09", "review_by": "2026-12-30", "assessment": "Later."}]
    assert se.standing_records(rows, date(2026, 12, 2), kind="judgement") == []
    records = se.standing_records(rows, date(2026, 12, 6), kind="judgement")
    assert [r["id"] for r in records] == ["jdg-1"]
    # shared words only: a candidate link, never a relationship or a reason
    events = [ev(1, "Subsea cable faults in Asia region slow routing for Australian traffic", "APNIC Blog")]
    sections = dict(se.build(events, set(), regulation=[], incidents=[], pirs=[], records=records, today=date(2026, 12, 6), domains=DOMAINS))
    text = "\n".join(sections[se.SIGNIFICANCE_HEADING])
    assert "Why it matters" not in text
    assert "Candidate link, not assessed: shares subject terms with [standing judgement jdg-1, 2026-12-03, moderate confidence]" in text
    assert "Competing explanation" not in "\n".join(sections[se.CONNECTIONS_HEADING])
    # the record cites the same document: carried by the record, not listed again
    records = [dict(records[0], evidence=[{"ref": "R1", "url": "https://x/1"}])]
    sections = dict(se.build(events, set(), regulation=[], incidents=[], pirs=[], records=records, today=date(2026, 12, 6), domains=DOMAINS))
    text = "\n".join(sections[se.SIGNIFICANCE_HEADING])
    assert "Subsea cable" not in text and "1 already cited as evidence in the standing record (jdg-1)" in text
    conn = "\n".join(sections[se.CONNECTIONS_HEADING])
    assert "is cited as evidence in [standing judgement jdg-1" in conn
    assert "Competing explanation [standing judgement jdg-1" in conn and "Implication (second order)" in conn
    hz = "\n".join(sections[se.HORIZONS_HEADING])
    assert "Next 7 days:" in hz and "check by 2026-12-10" in hz and "key assumption that repair ships remain scarce" in hz


def test_without_record_or_requirement_context_is_marked_rule_based():
    events = [ev(1, "Minister announces sanctions on shipping network", "UK Foreign Office")]
    text = "\n".join(dict(se.build(events, set(), regulation=[], incidents=[], pirs=[], records=[], today=date(2026, 12, 6),
                                   domains=DOMAINS))[se.SIGNIFICANCE_HEADING])
    assert "Context [rule-based]: State action abroad changes exposure." in text and "Why it matters" not in text


def test_cross_domain_connection_is_stated_as_shared_terms_only():
    events = [ev(1, "Sanctions after Red Sea shipping attacks force rerouting of container fleets", "UK Foreign Office"),
              ev(2, "Red Sea rerouting shifts internet cable repair fleets worldwide", "APNIC Blog")]
    sections = dict(se.build(events, set(), regulation=[], incidents=[], pirs=[], records=[], today=date(2026, 12, 6), domains=DOMAINS))
    assert any("Candidate link, not assessed: shares subject terms with" in x for x in sections[se.SIGNIFICANCE_HEADING])
    assert any(x.startswith("- Candidate link, not assessed:") for x in sections[se.CONNECTIONS_HEADING])


def test_empty_domains_map_reads_no_breadth():
    assert se.breadth_candidates([ev(1, "sanctions", "UK Foreign Office")], set(), {}) == []


def test_today_is_the_melbourne_date():
    assert se.today_of(datetime(2026, 12, 5, 20, 5, tzinfo=timezone.utc)) == date(2026, 12, 6)


@pytest.mark.timeout(120)
def test_assess_morning_inserts_sections_only_with_the_flag(monkeypatch):
    from intelligence import eod_assessment as ea
    monkeypatch.setattr(se, "load_records", lambda today: [])
    now = datetime(2026, 12, 5, 20, 5, tzinfo=timezone.utc)
    events = [{**ev(1, "Foreign Secretary announces sanctions after missile strikes", "UK Foreign Office", at="2026-12-05T18:00:00+00:00"),
               "geography": "GB", "published_at": "2026-12-05T18:00:00+00:00"}]
    monkeypatch.delenv(se.FLAG, raising=False)
    off = [h for h, _ in ea.assess_morning(events, None, now=now)]
    assert se.SIGNIFICANCE_HEADING not in off
    monkeypatch.setenv(se.FLAG, "1")
    on = ea.assess_morning(events, None, now=now)
    heads = [h for h, _ in on]
    assert heads.index(se.SIGNIFICANCE_HEADING) == 2 and se.HORIZONS_HEADING in heads
    assert [h for h in heads if h not in (se.SIGNIFICANCE_HEADING, se.CONNECTIONS_HEADING, se.HORIZONS_HEADING)] == off
    assert dict(on)[se.SIGNIFICANCE_HEADING][0].startswith("- [World · geopolitics and security]")


@pytest.mark.timeout(120)
def test_reader_block_puts_standing_assessments_first_then_consequence_then_the_rest():
    from intelligence import brief_compact as bc
    from intelligence import brief_editorial as be_
    full = "\n".join([f"<b>{se.SIGNIFICANCE_HEADING}</b>",
                      "- [World · geopolitics and security] Sanctions on shipping network (UK Foreign Office; official statement) [00000001]",
                      "    Significance: stated consequence (sanctions); wide scope (international); anticipates a development (will); connects.",
                      "    Why it matters: [rule-based] State action abroad changes exposure.",
                      "- [Intellectual · security research] Novel attack paper (arXiv; research) [00000002]",
                      "    Significance: novel finding (novel); touches a strategic interest (quantum).",
                      "- Not shown, lower significance: 4 intellectual."])
    _, sections = bc._sections(full)
    out = be_._significance_block(sections, ["• standing development"])
    assert out[0] == "• standing development"
    assert out[1].startswith("• <b>World · geopolitics and security:</b> Sanctions")
    assert out[2] == "  Selected for: stated consequence (sanctions); wide scope (international)."
    assert 1 < next(i for i, x in enumerate(out) if "Novel attack paper" in x)
    assert out[-1].startswith("• Not shown")
    assert be_._significance_block([], ["• standing development"]) == ["• standing development"]


@pytest.mark.timeout(120)
def test_reader_does_not_restate_register_lines_given_in_the_previous_edition():
    from intelligence import brief_compact as bc
    from intelligence import brief_editorial as be_
    full = "\n".join([f"<b>{se.HORIZONS_HEADING}</b>", "Next 7 days:",
                      "- Second cable fault reported; check by 2026-12-10 [standing judgement jdg-1, 2026-12-03, moderate confidence]",
                      "- Repair ship deployed; check by 2026-12-11 [standing judgement jdg-1, 2026-12-03, moderate confidence]"])
    _, sections = bc._sections(full)
    previous = "• Second cable fault reported; check by 2026-12-10 [standing judgement jdg-1, 2026-12-03, moderate confidence]"
    out = be_._significance_extra(sections, se.HORIZONS_HEADING, previous)
    assert out[0] == "<i>Next 7 days:</i>" and "Repair ship deployed" in out[1]
    assert not any("Second cable fault" in x for x in out)
    assert out[-1].startswith("• Not restated: 1 line(s) unchanged")


@pytest.mark.timeout(120)
def test_a_reason_already_given_is_referred_to_not_restated():
    from intelligence import brief_compact as bc
    from intelligence import brief_editorial as be_
    why = "    Why it matters: [standing judgement jdg-1, 2026-12-03, moderate confidence] Cable faults raise routing concentration risk."
    full = "\n".join([f"<b>{se.SIGNIFICANCE_HEADING}</b>", "- [Strategic · cyber] First item (S; news) [00000001]",
                      "    Significance: wide scope (global).", why, "    Why it matters: [rule-based] Same context.",
                      "- [Strategic · cyber] Second item (S; news) [00000002]", "    Significance: wide scope (global).", why,
                      "    Why it matters: [rule-based] Same context."])
    _, sections = bc._sections(full)
    out = be_._significance_block(sections, [])
    assert sum("Cable faults raise" in x for x in out) == 1
    assert "  Why it matters: bears on [standing judgement jdg-1, 2026-12-03, moderate confidence] (stated earlier)." in out
    assert sum("Same context" in x for x in out) == 1


# ── increment 4 (Captain, 8 Dec 2026) ─────────────────────────────────────────

def test_routine_enforcement_and_vendor_incidents_are_counted_not_ranked():
    ban = reg("aaaaaaaa-1", "ASIC permanently bans former adviser from providing financial services", True)
    insurer = reg("bbbbbbbb-1", "ASIC sues insurer over life insurance product", True)
    vendor = se.Candidate(ref="cccccccc-1", title="Disruption with some services", summary="", source="GitHub Status", layer="strategic",
                          domain="service disruption abroad", kind="news", origin="incident", consequence=True, lines=["- Disruption (x)"])
    sections = dict(se.build([], set(), regulation=[ban, insurer], incidents=[vendor], pirs=[], records=[], today=date(2026, 12, 6),
                             domains=DOMAINS))
    text = "\n".join(sections[se.SIGNIFICANCE_HEADING])
    assert "sues insurer" in text and "permanently bans" not in text and "Disruption (x)" not in text
    assert ("- Routine, not ranked: 1 regulator action against an individual (1 ASIC); 1 vendor service incident abroad (1 GitHub Status)."
            in text)


def test_a_sum_of_money_is_not_scope_but_people_affected_are():
    money = se.breadth_candidates([ev(1, "Minister announces $40 million for roads", "UK Foreign Office")], set(), DOMAINS)[0]
    people = se.breadth_candidates([ev(1, "Outage leaves millions of customers offline", "UK Foreign Office")], set(), DOMAINS)[0]
    assert not any(b.startswith(se.SCOPE) for b in se.assess(money).basis)
    assert any(b.startswith(se.SCOPE) for b in se.assess(people).basis)


def test_items_shown_in_the_previous_edition_and_back_catalogue_are_not_listed_again():
    events = [ev(1, "Minister announces sanctions on shipping network", "UK Foreign Office")]
    text = "\n".join(dict(se.build(events, set(), regulation=[], incidents=[], pirs=[], records=[], today=date(2026, 12, 6), domains=DOMAINS,
                                   previous_refs=frozenset({"00000001"}), backlog=7))[se.SIGNIFICANCE_HEADING])
    assert "sanctions on shipping" not in text
    assert "1 shown in the previous edition" in text and "7 item(s) first collected since the previous edition but published before it" in text


def test_items_without_a_stated_publication_time_are_listed_labelled_in_any_domain_and_ranked_alike():
    label = "publication date not stated; newly collected, not confirmed as newly published"
    plain = ev(1, "Minister announces sanctions on shipping network", "UK Foreign Office")
    undated = {**ev(2, "Minister announces sanctions on shipping network", "UK Foreign Office"), "id": "00000002" + "0" * 24}
    a = se.breadth_candidates([plain], set(), DOMAINS)[0]
    b = se.breadth_candidates([{**undated, "_dating": label}], set(), DOMAINS)[0]
    assert b.dating == label and a.dating == ""
    se.assess(a), se.assess(b)
    assert a.basis == b.basis and a.key()[:5] == b.key()[:5]            # the label never changes the ranking
    line = se.candidate_lines(b, {}, DOMAINS, {})[0]
    assert label in line


def test_new_means_published_within_the_edition_window():
    from datetime import datetime, timezone

    from intelligence import eod_assessment as ea
    since = datetime(2026, 12, 5, 7, 0, tzinfo=timezone.utc)                  # 18:00 Melbourne
    assert ea.published_since({"published_at": "2026-12-05T08:00:00+00:00"}, since)
    assert not ea.published_since({"published_at": "2026-12-04T23:00:00+00:00"}, since)     # older: newly collected, not new
    assert not ea.published_since({"published_at": None}, since)                             # undated: never new
    assert not ea.published_since({}, since)
    assert ea.publication_status({"published_at": "2026-12-06T00:00:00+00:00"}, since) == ea.PUB_NEW            # later date
    assert ea.publication_status({"published_at": "2026-12-05T00:00:00+00:00"}, since) == ea.PUB_TIME_UNKNOWN   # same day: no assumed time
    assert ea.publication_status({"published_at": "2026-12-04T00:00:00+00:00"}, since) == ea.PUB_EARLIER
    assert ea.publication_status({"published_at": None}, since) == ea.PUB_UNDATED
    assert not ea.published_since({"published_at": "2026-12-05T00:00:00+00:00"}, since)


def test_publication_dates_never_change_what_a_replay_can_see():
    """Availability is by collection time only: an item collected after the cutoff is absent whatever its stated publication date."""
    import inspect
    import sys
    sys.path.insert(0, "tools/intelligence")
    import replay_briefs as rb
    src = inspect.getsource(rb.Snapshot.getter)
    assert 'r["_at"] <= asof' in src and "published" not in src


def test_policy_items_admit_only_items_published_in_the_window_when_the_rule_is_on(monkeypatch):
    from datetime import datetime, timezone

    from intelligence import eod_assessment as ea
    since, now = datetime(2026, 12, 7, 7, 0, tzinfo=timezone.utc), datetime(2026, 12, 7, 20, 0, tzinfo=timezone.utc)
    base = {"source": "ASIC News Centre", "collected_at": "2026-12-07T19:05:00+00:00", "summary": ""}
    events = [{**base, "id": "a" * 32, "title": "ASIC sues bank over unfair fees", "published_at": "2026-12-03T00:00:00+00:00"},
              {**base, "id": "b" * 32, "title": "ASIC sues insurer over claims handling", "published_at": None},
              {**base, "id": "c" * 32, "title": "ASIC sues lender over hardship failures", "published_at": "2026-12-07T10:00:00+00:00"}]
    for f in (ea.PUBLISHED_WINDOW_FLAG, "EDITION_SIGNIFICANCE_V1"):
        monkeypatch.delenv(f, raising=False)
    assert len(ea.policy_items(events, since, now)) == 3                     # production default unchanged
    monkeypatch.setenv(ea.PUBLISHED_WINDOW_FLAG, "1")
    items = {p.title: p for p in ea.policy_items(events, since, now)}
    assert "ASIC sues bank over unfair fees" not in items                    # stated as published before the window
    assert items["ASIC sues lender over hardship failures"].dating == ""       # newly published
    undated = items["ASIC sues insurer over claims handling"]                # kept, never claimed as newly published
    assert "publication date not stated; newly collected, not confirmed as newly published" in undated.line()
    same_day = [{**base, "id": "d" * 32, "title": "APRA releases prudential standard update", "published_at": "2026-12-07T00:00:00+00:00"}]
    line = ea.policy_items(same_day, since, now)[0].line()
    assert "dated 2026-12-07, time not stated; newly collected, not confirmed as newly published" in line


def test_dropped_bullet_takes_its_commentary_and_empty_subheadings_go(monkeypatch):
    from intelligence import brief_editorial as be_
    monkeypatch.setenv("BRIEF_READER_EDITORIAL_V1", "1")
    lines = ["<b>PRIORITY DEVELOPMENTS ACROSS DOMAINS, BY SIGNIFICANCE</b>",
             "• <b>Strategic · regulation:</b> ASIC fines broker two million dollars for leaking client deals to media outlets",
             "  Selected for: a regulator's decision.",
             "• <b>Strategic · regulation:</b> ASIC fines broker two million dollars for leaking client deals to media outlets again",
             "  Selected for: corroborated.", "", "<b>TODAY'S FORWARD WATCH</b>", "<i>Next 7 days:</i>", "<i>1 to 3 months:</i>",
             "• Council statement; threshold: new step", "<i>Strategic:</i>", "• Not restated: 2 line(s) unchanged.", ""]
    out = be_._once(lines, "")
    assert "  Selected for: corroborated." not in out and "  Selected for: a regulator's decision." in out
    assert "<i>Next 7 days:</i>" not in out and "<i>1 to 3 months:</i>" in out and "<i>Strategic:</i>" not in out


def test_executive_states_what_the_edition_adds_and_that_it_is_not_assessed():
    from intelligence import brief_compact as bc
    from intelligence import brief_editorial as be_
    full = "\n".join([f"<b>{se.SIGNIFICANCE_HEADING}</b>", "- [World · geopolitics and security] Sanctions (UK Foreign Office) [00000001]",
                      "- [Strategic · cyber] Exposure (SANS) [00000002]", "- Not listed again: 2 already cited as evidence in the standing record (jdg-1)."])
    _, sections = bc._sections(full)
    expected = ("Beyond the standing assessments, this edition lists 2 development(s) (geopolitics and security, cyber), selected on stated "
                "criteria and not yet assessed against the standing record. 2 further development(s) are already evidence in the standing "
                "assessments above.")
    assert be_._significance_opening(sections) == [expected]


def test_an_item_meeting_no_criterion_is_not_listed_to_fill_the_page():
    events = [ev(1, "Weekly reading list", "Psychology Today — Work"), ev(2, "Minister announces sanctions on shipping network", "UK Foreign Office")]
    text = "\n".join(dict(se.build(events, set(), regulation=[], incidents=[], pirs=[], records=[], today=date(2026, 12, 6),
                                   domains=DOMAINS))[se.SIGNIFICANCE_HEADING])
    assert "sanctions on shipping" in text and "Weekly reading list" not in text and "1 intellectual" in text


# ── Australian-dependency criterion (9 Dec): headline names a dependency from config/dependency_knowledge.json ──

def _deps(excluded=("port", "data", "bank")):
    return se.load_dependencies(list(excluded))


def _brd(title, source="UK Foreign Office", origin="breadth"):
    return se.Candidate(ref="d" * 8 + "-x", title=title, summary="", source=source, layer="world", domain="geopolitics and security",
                        kind="official", origin=origin)


def test_dependency_named_in_a_headline_abroad_is_a_labelled_criterion():
    c = se.assess(_brd("Tanker attacked near Strait of Hormuz"), None, _deps())
    assert c.dependency == "fuel-imports"
    assert any(b.startswith(se.DEPENDENCY) and "fuel-imports" in b for b in c.basis)
    line = se.context_line(c, {"domains": DOMAINS["domains"], "dependencies": _deps()})
    assert "[rule-based; inference, not reported]" in line


def test_generic_terms_are_ignored_and_summary_mentions_do_not_count():
    assert se.assess(_brd("Central bank publishes data on bank lending"), None, _deps()).dependency == ""
    c = _brd("Ministers meet in Geneva")
    c.summary = "Talks touched on oil and shipping."
    assert se.assess(c, None, _deps()).dependency == ""


def test_dependency_criterion_only_for_developments_abroad():
    for origin in ("regulation", "incident"):
        assert se.assess(_brd("Fuel tanker delayed", origin=origin), None, _deps()).dependency == ""


def test_dependency_criterion_unassessed_without_knowledge(tmp_path):
    missing = se.load_dependencies([], tmp_path / "absent.json")
    assert missing == []
    assert se.assess(_brd("Tanker attacked near Strait of Hormuz"), None, missing).dependency == ""
    assert se.assess(_brd("Tanker attacked near Strait of Hormuz")).dependency == ""


def test_consequence_with_dependency_outranks_consequence_alone():
    a = se.assess(_brd("Sanctions imposed on tanker fleet"), None, _deps())
    b = se.assess(_brd("Sanctions imposed on football club"), None, _deps())
    for c in (a, b):
        c.tier = 1 if c.consequence else 2
    assert a.consequence and b.consequence
    shown, _ = se.order([b, a], limit=1)
    assert shown == [a]


def test_edition_map_loads_dependencies_less_its_exclusions():
    d = se.load_domains()
    assert d["dependencies"], "shipped dependency knowledge should load"
    rx = {x["id"]: x["rx"] for x in d["dependencies"]}
    assert not rx["identity-data"].search("new data published") and rx["fuel-imports"].search("Hormuz")
    assert not any(x["rx"].search("10,000 customers") for x in d["dependencies"])


def test_reader_always_keeps_the_named_dependency_criterion():
    from intelligence import brief_editorial as be
    parts = ["stated consequence (sanctions)", "wide scope (global)", f"{se.DEPENDENCY} (fuel-imports: tanker)"]
    assert be._reader_criteria(parts) == ["stated consequence (sanctions)", f"{se.DEPENDENCY} (fuel imports)"]
    assert be._reader_criteria(parts[:2]) == parts[:2]


def test_reader_states_australian_relevance_and_editorial_pass_keeps_it():
    from intelligence import brief_editorial as be
    from intelligence import reader_editorial as re_
    sections = [(se.SIGNIFICANCE_HEADING, ["- [World · trade and shipping] Tanker attacked (gCaptain; specialist analysis) [abcd1234]",
                                           f"    Significance: stated consequence (attacked); {se.DEPENDENCY} (fuel-imports: tanker)."])]
    lines = [x for _, ls in be._significance_entries(sections) for x in ls]
    rel = [x for x in lines if "Australian relevance" in x]
    assert rel == ["  Australian relevance [rule-based inference, not reported]: fuel imports."]
    assert rel[0] in re_.edit("\n".join(lines)).splitlines()


def test_coverage_names_mapped_domains_with_no_collected_report_in_the_window():
    events = [ev(1, "Anything at all", "UK Foreign Office"), ev(2, "Status page", "Snowflake Status")]
    gaps = se.coverage_gaps(events, DOMAINS)
    assert gaps == {"world": [], "strategic": ["internet infrastructure"],
                    "intellectual": ["behaviour and organisations", "security research"]}
    line = se.coverage_line(gaps)[0]
    assert line.startswith("- Coverage:") and "not evidence of stability" in line and "geopolitics" not in line
    assert se.coverage_line(se.coverage_gaps([ev(i, "x", s) for i, s in enumerate(DOMAINS["sources"])], DOMAINS)) == []


def test_coverage_line_reaches_the_reader_form():
    from intelligence import brief_editorial as be
    from intelligence import reader_editorial as re_
    line = se.coverage_line({"world": ["economy and trade"]})[0]
    lines = [x for _, ls in be._significance_entries([(se.SIGNIFICANCE_HEADING, [line])]) for x in ls]
    assert len(lines) == 1 and "economy and trade" in lines[0]
    assert lines[0] in re_.edit("\n".join(lines)).splitlines()


def test_coverage_names_a_wholly_silent_layer_once():
    line = se.coverage_line(se.coverage_gaps([], DOMAINS), DOMAINS)[0]
    assert "all world domains" in line and "all intellectual domains" in line and "all strategic domains" in line


# ── publisher rights are re-checked at selection and fail closed (Codex 9 Dec, PR 935) ──────────────────────────────────────────

SUMMARY = "Restricted summary wording that only a full-rights source may contribute"


def _text(sections):
    return "\n".join(line for lines in sections.values() for line in lines)


def _build(events, rights=None):
    return dict(se.build(events, set(), regulation=[], incidents=[], pirs=[], records=[], today=date(2026, 12, 6), domains=DOMAINS,
                         rights=rights))


def test_a_source_that_became_headline_only_loses_its_summary_but_keeps_title_and_link():
    e = ev(1, "Minister announces sanctions on shipping network", "UK Foreign Office", SUMMARY)
    out, counts = se.apply_rights([e], (set(), {"uk foreign office": "metadata"}), set(DOMAINS["sources"]))
    assert out[0]["summary"] == "" and out[0]["title"] == e["title"] and out[0]["url"] == e["url"]
    assert counts == {"headline": 1, "withheld": 0}
    assert se.apply_rights([e], FULL, set(DOMAINS["sources"]))[0][0]["summary"] == SUMMARY


def test_no_summary_text_reaches_selection_for_a_headline_only_source(monkeypatch):
    seen = []
    real = se.assess
    monkeypatch.setattr(se, "assess", lambda c, *a, **k: (seen.append((c.summary, [t for _, t in c.story])), real(c, *a, **k))[1])
    events = [ev(1, "Minister announces sanctions on shipping network", "UK Foreign Office", SUMMARY)]
    _build(events, rights=(set(), {"uk foreign office": "metadata+ai"}))
    assert seen and all(summary == "" and all(t == "" for t in story) for summary, story in seen)
    seen.clear()
    _build(events, rights=FULL)
    assert seen[0][0] == SUMMARY


def test_a_paused_or_denied_source_is_dropped_and_the_reader_is_told_nothing_is_evidence_of_quiet():
    events = [ev(1, "Minister announces sanctions on shipping network", "UK Foreign Office", SUMMARY)]
    text = _text(_build(events, rights=({"uk foreign office"}, {})))
    assert "Minister announces" not in text and "publisher rights" in text and "not evidence of quiet" in text


def test_rights_that_cannot_be_read_use_nothing_from_any_mapped_source(monkeypatch):
    monkeypatch.setattr(se, "current_rights", lambda: None)
    events = [ev(1, "Minister announces sanctions on shipping network", "UK Foreign Office", SUMMARY),
              ev(2, "Researchers show practical attack", "arXiv Cryptography and Security", SUMMARY)]
    text = _text(_build(events))
    assert "Minister announces" not in text and "Researchers show" not in text and "publisher rights" in text


def test_rights_lookup_failure_in_the_scheduler_module_fails_closed(monkeypatch):
    from core.security import public_agent_route as route

    def boom(*a, **k):
        raise OSError("unreadable")
    monkeypatch.setattr(se, "current_rights", _REAL_CURRENT_RIGHTS)
    monkeypatch.setattr(route, "source_rights", boom)
    assert se.current_rights() is None
    assert se.source_use_now("UK Foreign Office", "", None) == ""
    assert se.source_use_now("UK Foreign Office", "", ("not a rights pair", {})) == ""


def test_rights_are_read_at_every_build_so_a_change_after_configuration_takes_effect(monkeypatch):
    state = {"rights": FULL}
    monkeypatch.setattr(se, "current_rights", lambda: state["rights"])
    events = [ev(1, "Minister announces sanctions on shipping network", "UK Foreign Office", SUMMARY)]
    assert "Minister announces" in _text(_build(events))
    state["rights"] = ({"uk foreign office"}, {})
    assert "Minister announces" not in _text(_build(events))


def test_unmapped_sources_are_not_judged_or_counted():
    events = [ev(2, "Status page incident resolved", "Snowflake Status")]
    out, counts = se.apply_rights(events, ({"snowflake status"}, {}), set(DOMAINS["sources"]))
    assert out == events and counts["withheld"] == 0


def test_with_the_reader_flag_off_the_once_pass_is_as_on_main(monkeypatch):
    """PR 935 assurance (9 Dec): sub-headings and commentary handling are the reader form's; flag off, the pass is unchanged."""
    from intelligence import brief_editorial as be_
    monkeypatch.delenv("BRIEF_READER_EDITORIAL_V1", raising=False)
    lines = ["<b>PRIORITY INTELLIGENCE</b>", "• <b>Strategic · regulation:</b> ASIC fines broker two million dollars for leaking deals",
             "  Selected for: a regulator's decision.", "• <b>Strategic · regulation:</b> ASIC fines broker two million dollars for leaking deals again",
             "  Selected for: corroborated.", "", "<b>TODAY'S FORWARD WATCH</b>", "<i>Next 7 days:</i>", "<i>1 to 3 months:</i>",
             "• Council statement; threshold: new step"]
    out = be_._once(lines, "")
    assert "<i>Next 7 days:</i>" in out and "  Selected for: corroborated." in out     # nothing orphan-trimmed, no sub-heading removed


def test_with_the_reader_flag_off_watch_items_are_read_as_on_main(monkeypatch):
    from intelligence import brief_editorial as be_
    monkeypatch.delenv("BRIEF_READER_EDITORIAL_V1", raising=False)
    assert be_._reader_on() is False
    monkeypatch.setenv("BRIEF_READER_EDITORIAL_V1", "1")
    assert be_._reader_on() is True


def test_regulation_and_incident_candidates_obey_rights_too(monkeypatch):
    def cand(origin, title, source):
        return se.Candidate(ref=f"{origin[:3]}00000-1", title=title, summary="", source=source, layer="strategic", domain="regulation", kind="official",
                            origin=origin, consequence=True, sources=(source,), lines=[f"- {title}"])
    pool = {"regulation": [cand("regulation", "Paused regulator decision", "ASIC"), cand("regulation", "Open regulator decision", "AEMO")],
            "incidents": [cand("incident", "Paused incident abroad", "ASIC")]}

    def run(rights):
        return _text(dict(se.build([], set(), regulation=list(pool["regulation"]), incidents=list(pool["incidents"]), pirs=[], records=[],
                                   today=date(2026, 12, 6), domains=DOMAINS, rights=rights)))
    text = run(({"asic"}, {}))
    assert "Paused regulator decision" not in text and "Paused incident abroad" not in text and "Open regulator decision" in text
    assert "publisher rights" in text
    monkeypatch.setattr(se, "current_rights", lambda: None)
    text = run(None)
    assert "regulator decision" not in text and "incident abroad" not in text


def test_a_regulation_candidate_with_no_known_source_is_not_used(monkeypatch):
    c = se.Candidate(ref="reg00000-1", title="Unsourced decision", summary="", source="", layer="strategic", domain="regulation", kind="official",
                     origin="regulation", consequence=True, lines=["- Unsourced decision"])
    out = _text(dict(se.build([], set(), regulation=[c], incidents=[], pirs=[], records=[], today=date(2026, 12, 6), domains=DOMAINS,
                              rights=(set(), {}))))
    assert "Unsourced decision" not in out
    named = se.Candidate(ref="reg00000-2", title="Named decision", summary="", source="ASIC", layer="strategic", domain="regulation", kind="official",
                         origin="regulation", consequence=True, lines=["- Named decision"])
    out = _text(dict(se.build([], set(), regulation=[named], incidents=[], pirs=[], records=[], today=date(2026, 12, 6), domains=DOMAINS,
                              rights=(set(), {}))))
    assert "Named decision" in out
