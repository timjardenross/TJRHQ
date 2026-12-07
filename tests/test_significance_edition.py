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
    assert any("ASIC publishes quarterly" in x for x in lines)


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
    events = [ev(1, "Subsea cable faults in Asia region slow routing for Australian traffic", "APNIC Blog")]
    sections = dict(se.build(events, set(), regulation=[], incidents=[], pirs=[], records=records, today=date(2026, 12, 6), domains=DOMAINS))
    text = "\n".join(sections[se.SIGNIFICANCE_HEADING])
    assert "Why it matters: [standing judgement jdg-1, 2026-12-03, moderate confidence]" in text
    conn = "\n".join(sections[se.CONNECTIONS_HEADING])
    assert "Competing explanation [standing judgement jdg-1" in conn and "Implication (second order)" in conn
    hz = "\n".join(sections[se.HORIZONS_HEADING])
    assert "Next 7 days:" in hz and "check by 2026-12-10" in hz and "key assumption that repair ships remain scarce" in hz


def test_without_record_or_requirement_context_is_marked_rule_based():
    events = [ev(1, "Minister announces sanctions on shipping network", "UK Foreign Office")]
    text = "\n".join(dict(se.build(events, set(), regulation=[], incidents=[], pirs=[], records=[], today=date(2026, 12, 6),
                                   domains=DOMAINS))[se.SIGNIFICANCE_HEADING])
    assert "Why it matters: [rule-based] State action abroad changes exposure." in text


def test_cross_domain_connection_is_stated_as_shared_terms_only():
    events = [ev(1, "Red Sea shipping attacks force rerouting of container fleets", "UK Foreign Office"),
              ev(2, "Red Sea rerouting shifts internet cable repair fleets", "APNIC Blog")]
    sections = dict(se.build(events, set(), regulation=[], incidents=[], pirs=[], records=[], today=date(2026, 12, 6), domains=DOMAINS))
    assert any("causal link not established" in x for x in sections[se.SIGNIFICANCE_HEADING])
    assert any("not established [rule-based]" in x for x in sections[se.CONNECTIONS_HEADING])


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
def test_reader_block_orders_consequence_first_then_standing_developments_then_the_rest():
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
    assert out[0].startswith("• <b>World · geopolitics and security:</b> Sanctions")
    assert out[1] == "  Selected for: stated consequence (sanctions); wide scope (international)."
    assert out.index("• standing development") < next(i for i, x in enumerate(out) if "Novel attack paper" in x)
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
