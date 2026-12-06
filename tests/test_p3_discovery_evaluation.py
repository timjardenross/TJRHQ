"""Priority 3 Increment 1 (items 1, 2, 4, 5, 6 and evaluation). Invented fixtures; every store is under tmp_path; no network."""
import json
from datetime import datetime, timedelta, timezone

import pytest

from intelligence import brief_compact
from intelligence import brief_evidence as be
from intelligence import discovery_selection as ds
from intelligence import judgements as jd
from intelligence import p3_evaluation as pe
from intelligence.classification.disposition import technical_disposition
from intelligence.models import ClassifiedEvent
from intelligence.ranking import ranker

NOW = datetime(2026, 12, 4, 7, 0, tzinfo=timezone.utc)
BOTH = {ds.WATCH_FLAG: "1", ds.VALUE_FLAG: "1"}


@pytest.fixture(autouse=True)
def _isolated(monkeypatch, tmp_path):
    for flag in (ds.WATCH_FLAG, ds.VALUE_FLAG, pe.FLAG, ranker.CORROBORATION_FLAG, ranker.RESEARCH_CAP_FLAG):
        monkeypatch.delenv(flag, raising=False)
    monkeypatch.setenv(jd.DIR_ENV, str(tmp_path / "register"))
    monkeypatch.setattr(ranker, "_load_srs_scores", lambda: None)
    monkeypatch.setattr(ranker, "_SRS_CACHE", {"none": 1.0})


def event(n, title, source, summary="", hours=2):
    when = (NOW - timedelta(hours=hours)).isoformat()
    return {"id": f"{n:08d}-0000", "title": title, "summary": summary, "source": source, "geography": "GLOBAL",
            "collected_at": when, "published_at": when, "url": f"https://example.org/{n}"}


BANK = event(1, "Cyberattack on Example Bank exposes customer data, disrupts transactions", "Example Cyber Wire",
             "Example Bank said a cyberattack exposed customer data and disrupted card transactions.")
OPERATOR = event(2, "AEMO identifies major incident with its API systems", "Example Energy Blog",
                 "A major incident was declared for the market interfaces.")
IDEA = event(3, "ACSC research on experiences of AI-enabled offensive security tools", "ACSC Advisories",
             "The study describes how AI security tools behaved in testing.")


def ev(*events):
    return be.build_evidence(list(events), now=NOW, window_hours=24)


# ── watch items ──────────────────────────────────────────────────────────────

def test_single_source_high_consequence_is_labelled_and_not_corroborated():
    evidence = ev(BANK, OPERATOR)
    before = [(i.evidence_status, i.priority, i.publishers) for i in evidence.incidents]
    lines = "\n".join(ds.section_lines(evidence, env={ds.WATCH_FLAG: "1"}))
    assert "REPORTED, NOT VERIFIED" in lines and "Example Bank" in lines and "AEMO" in lines
    assert "Single source; not confirmed or corroborated." in lines
    assert before == [(i.evidence_status, i.priority, i.publishers) for i in evidence.incidents]
    assert all(i.evidence_status != "corroborated" for i in ds.watch_items(evidence))


def test_two_publishers_are_not_a_single_source_watch_item():
    second = {**BANK, "id": "00000009-0000", "source": "iTnews", "url": "https://example.org/9", "title": "Example Bank cyberattack disrupts customer card transactions",
              "summary": "Customers of Example Bank could not complete transactions after intruders took records."}
    assert not ds.watch_items(ev(BANK, second))


def test_watch_cap_and_already_shown():
    more = [event(10 + n, f"Ransomware outage at Water Utility {name} disrupts supply", f"Source {name}", "Supply was disrupted by ransomware.")
            for n, name in enumerate(("Alpha", "Bravo", "Charlie", "Delta"))]
    assert len(ds.watch_items(ev(*more))) <= ds.LIMIT
    assert not ds.watch_items(ev(BANK), shown=f"• {BANK['title']}")


def test_research_and_hypothetical_headlines_are_not_watch_items():
    paper = {**BANK, "source": "arXiv Cryptography and Security", "url": "https://arxiv.org/abs/1"}
    maybe = event(5, "Example Bank outage could disrupt payments", "Example Cyber Wire", "An outage could follow.")
    assert not ds.watch_items(ev(paper)) and not ds.watch_items(ev(maybe))


# ── value without consequence ────────────────────────────────────────────────

def test_value_item_carries_no_consequence_claim():
    lines = ds.section_lines(ev(IDEA), env={ds.VALUE_FLAG: "1"})
    assert lines[1] == f"<b>{ds.VALUE_HEADING}</b>"
    assert lines[2] == f"• {IDEA['title']} (ACSC Advisories)."
    assert not any(w in lines[2].lower() for w in ("impact", "consequence", "risk to", "escalat"))


# ── integration point ────────────────────────────────────────────────────────

BRIEF = f"<b>TITLE</b>\n• something\n\n<b>INTELLIGENCE LIMITATIONS</b>\nlimits\n\n{brief_compact.MARKER}\n\nfull detail"


def test_flags_off_returns_the_same_text_and_loads_nothing():
    def loader():
        raise AssertionError("must not be read")
    assert ds.add_to_brief(BRIEF, loader, env={}) is BRIEF


def test_sections_go_in_the_delivered_part_and_do_not_disturb_the_evening_split():
    out = ds.add_to_brief(BRIEF, [BANK, IDEA], now=NOW, env=BOTH)
    delivered = brief_compact.delivered_part(out)
    assert delivered.index(ds.WATCH_HEADING) < delivered.index("INTELLIGENCE LIMITATIONS")
    assert ds.VALUE_HEADING in delivered and out.endswith("full detail")
    assert "WORTH KNOWING" not in out and "inc-" not in out


def test_item_in_previous_brief_is_not_repeated_and_loader_failure_is_harmless():
    first = ds.add_to_brief(BRIEF, [BANK], now=NOW, env=BOTH)
    assert ds.add_to_brief(BRIEF, [BANK], previous=first, now=NOW, env=BOTH) == BRIEF

    def broken():
        raise RuntimeError("x")
    assert ds.add_to_brief(BRIEF, broken, env=BOTH) == BRIEF


# ── ranking ──────────────────────────────────────────────────────────────────

def classified(n, title, source, summary="", op=0.75, url=None):
    return ClassifiedEvent(
        event_id=str(n), source_id=f"s{n}", source_name=source, source_priority=3, source_confidence_weight=0.5, source_category="cyber",
        raw_title=title, raw_summary=summary, canonical_url=url or f"https://example.org/{n}", published_at=NOW, collected_at=NOW,
        dedup_hash=str(n), event_type="cyber", geography="GLOBAL", sector="cyber_security", operational_relevance=op, customer_impact="low",
        banking_relevance="low", cps230_relevance=False, dependency_risk=False, confidence=0.5)


HEAD = "Ransomware attack halts Example Port container terminal"


def test_two_shared_words_no_longer_earn_the_bonus(monkeypatch):
    batch = [classified(1, "Security update for Example router", "iTnews"), classified(2, "Security update on pensions policy", "ABC News")]
    assert ranker._cross_source_bonus(batch[0], batch) > 0          # the previous behaviour, unchanged with the flag off
    monkeypatch.setenv(ranker.CORROBORATION_FLAG, "1")
    assert ranker._cross_source_bonus(batch[0], batch) == 0


def test_syndicated_copies_do_not_raise_rank_but_independent_reports_do(monkeypatch):
    monkeypatch.setenv(ranker.CORROBORATION_FLAG, "1")
    one = classified(1, HEAD, "ABC News", "Operators at the port said ships were turned away overnight.")
    copies = [classified(2, f"{HEAD} - ABC News", "Google News - Cyber AU"), classified(3, HEAD, "Some Syndicator", one.raw_summary)]
    alone = ranker.rank([one])[0].rank_score
    assert {e.event_id: e.rank_score for e in ranker.rank([one, *copies])}["1"] == alone
    other = classified(4, "Example Port container terminal halted after ransomware", "BBC News",
                       "Freight firms reported delays and a government agency opened an investigation.")
    assert {e.event_id: e.rank_score for e in ranker.rank([one, other])}["1"] > alone


def test_common_series_label_is_not_a_story():
    assert not ranker.same_story("Accredited official statistics: Vehicle licensing statistics: 2026",
                                 "Accredited official statistics: Road lengths in Great Britain: 2026")


def test_research_cap_takes_preprints_out_of_brief_class(monkeypatch):
    paper = classified(1, "A cyber attack taxonomy", "arXiv Cryptography and Security")
    news = classified(2, "Cyber attack on Example Port", "iTnews")

    def disposition(e):
        return technical_disposition({"operational_relevance": e.operational_relevance, "rank_score": e.rank_score})[0]

    assert [disposition(e) for e in ranker.rank([paper])] == ["BRIEF"]
    monkeypatch.setenv(ranker.RESEARCH_CAP_FLAG, "1")
    ranked = {e.event_id: e for e in ranker.rank([paper, news])}
    assert disposition(ranked["1"]) != "BRIEF" and disposition(ranked["2"]) == "BRIEF"
    assert ranked["1"].operational_relevance == ranker.RESEARCH_RELEVANCE_CAP and paper.operational_relevance == 0.75


# ── evaluation ───────────────────────────────────────────────────────────────

def rows(n=30):
    return [{"event_id": f"e{i}", "raw_title": f"Invented item {i}", "suppressed": i % 3 == 0, "suppression_reason": "sport: invented",
             "disposition": ("REFERENCE", "WATCH")[i % 2], "brief_id": None, "intelligence_source_registry": {"source_name": "Example"}}
            for i in range(n)]


def test_seed_misses_are_recorded_once_through_the_existing_record_type(tmp_path):
    register = jd.Register(tmp_path / "m")
    assert pe.record_seed_misses(register) == 2 and pe.record_seed_misses(register) == 0
    assert [r["type"] for r in register.records()] == ["miss", "miss"]
    assert all("intelligence.judgements miss" in c for c in pe.miss_commands())


def test_seed_commands_are_accepted_by_the_existing_command(tmp_path):
    import shlex
    for command in pe.miss_commands():
        assert jd.main(shlex.split(command)[3:]) == 0
    assert len(jd.Register().records()) == 2 and pe.record_seed_misses() == 0


def test_sample_is_about_ten_mixed_reasons_and_offered_once(tmp_path):
    register = jd.Register(tmp_path / "s")
    assert pe.weekly_offer(rows(), register=register, now=NOW, env={}) == [] and not register.records()
    lines = pe.weekly_offer(rows(), register=register, now=NOW, env={pe.FLAG: "1"})
    assert "optional" in lines[0]
    items = register.records()[0]["items"]
    assert len(items) == pe.SAMPLE_SIZE and len({i["reason"] for i in items}) == 3
    assert pe.weekly_offer(rows(), register=register, now=NOW, env={pe.FLAG: "1"}) == []
    assert items == pe.pick_sample(rows(), pe.week_key(NOW))


def test_rating_capture_and_silence_means_nothing(tmp_path):
    register = jd.Register(tmp_path / "r")
    pe.weekly_offer(rows(), register=register, now=NOW, env={pe.FLAG: "1"})
    week = pe.week_key(NOW)
    assert pe.sample_summary(register.records()) == {"offered": 10, "rated": 0, "by_reason": {}}
    pe.record_rating(week, 2, "wanted", register=register)
    pe.record_rating(week, 2, "not_needed", register=register)
    summary = pe.sample_summary(register.records())
    assert summary["rated"] == 1 and sum(v["not_needed"] for v in summary["by_reason"].values()) == 1
    for bad in ((week, 99, "wanted"), (week, 1, "meh"), ("2000-W01", 1, "wanted")):
        with pytest.raises(ValueError):
            pe.record_rating(*bad, register=register)
    assert register.state() == ({}, [])                            # the judgement state ignores these records


def test_unused_measure_is_dropped_after_two_months():
    offered = {"type": "sample_offer", "at": (NOW - timedelta(days=70)).isoformat()}
    assert pe.measure_active([], "reject_sample", NOW)
    assert not pe.measure_active([offered], "reject_sample", NOW)
    used = {"type": "sample_rating", "at": (NOW - timedelta(days=5)).isoformat()}
    assert pe.measure_active([offered, used], "reject_sample", NOW)


def test_claim_audit_sample_and_check(tmp_path):
    register = jd.Register(tmp_path / "c")
    register.append([{"type": "judgement", "id": "J-X", "facts": [{"text": f"Invented fact {i}", "refs": ["R1"]} for i in range(30)],
                      "evidence": [{"ref": "R1", "source": "Example", "url": "https://example.org/a"}]}])
    assert pe.monthly_audit_offer(register=register, now=NOW, env={}) == []
    claims = pe.monthly_audit_offer(register=register, now=NOW, env={pe.FLAG: "1"})
    assert len(claims) == pe.AUDIT_SIZE and claims[0]["sources"][0]["url"]
    pe.record_claim_check(pe.month_key(NOW), claims[0]["claim_id"], "partly", register=register)
    assert register.records()[-1]["verdict"] == "partly"
    with pytest.raises(ValueError):
        pe.record_claim_check(pe.month_key(NOW), "C-none", "supported", register=register)


def test_proposal_uses_existing_format_and_rejected_is_kept(tmp_path):
    pid = pe.propose("Show single-source items", "Two items were not shown", "miss log entries", "A labelled watch section", root=tmp_path)
    assert pe.reject(pid, "not wanted", root=tmp_path)
    lines = [json.loads(x) for x in (tmp_path / "review" / "opportunities.jsonl").read_text().splitlines()]
    assert [x["opportunity_id"] for x in lines] == [pid, pid]
    assert lines[0]["automation_eligibility"] == "needs_signoff"
    assert lines[1]["rejection_reason"] == "not wanted"


def test_stored_corroboration_pairs_follow_the_same_rule(monkeypatch):
    from tools.intelligence.recompute_signal_scores import SignalScoreRecomputer

    def row(n, title, source):
        return {"event_id": str(n), "sector": "x", "raw_title": title, "published_at": NOW.isoformat(),
                "intelligence_source_registry": {"source_name": source}}

    data = [row(1, HEAD, "ABC News"), row(2, HEAD, "Some Syndicator"), row(3, "Example Port ransomware halts container terminal work", "BBC News"),
            row(4, "Attack halts nothing, says unrelated ransomware survey", "iTnews")]

    def pairs():
        job = SignalScoreRecomputer.__new__(SignalScoreRecomputer)
        job.dry_run, job.backfill, job.stats = True, True, {"errors": 0}
        job._fetch_all = lambda build, **_: [dict(r) for r in data]
        job._load_corroboration_rows = list
        job.compute_corroboration()
        return job.stats["corroboration_pairs_inserted"]

    before = pairs()
    monkeypatch.setenv(ranker.CORROBORATION_FLAG, "1")
    assert pairs() == 1 < before          # the original with the independent report; the copy pairs with nothing
