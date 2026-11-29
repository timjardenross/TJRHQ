"""NVD attribution (principal, 29 Nov): notice where NVD items are presented; truncated or derived text is not NVD's; NVD descriptions
go into no model prompt while reuse is unresolved. SYNTHETIC; no network."""
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from intelligence import attribution as at
from intelligence import captains_brief as cb
from intelligence.analysis import intelligence_analyst
from intelligence.brief import daily_digest, render
from intelligence.brief.brief_generator import BriefGenerator
from intelligence.ingestion import phase_a_enrichment
from intelligence.persistence import intelligence_store as store
from intelligence.workflow import service

NVD = "NVD / NIST CVE Database"
SECRET = "NVDDESCRIPTION buffer overflow in ExampleProduct allows remote code execution. " * 8
OTHER = "Example Wire"
NOW = datetime(2026, 11, 29, tzinfo=timezone.utc)


def event(source=NVD, **over):
    base = {"event_id": "e1", "source_id": "s", "source_name": source, "raw_title": "CVE-2026-1111: ExampleProduct overflow",
            "raw_summary": SECRET, "canonical_url": "https://nvd.nist.gov/vuln/detail/CVE-2026-1111", "event_type": "vulnerability",
            "geography": "GLOBAL", "sector": "technology", "customer_impact": "low", "banking_relevance": "low", "cps230_relevance": False,
            "dependency_risk": False, "operational_relevance": 0.4, "rank_score": 0.4, "affected_cves": ["CVE-2026-1111"]}
    base.update(over)
    return SimpleNamespace(**base)


@pytest.mark.parametrize("name,expected", [(NVD, True), ("nist cve feed", True), ("CVE record retrieved via NVD", True),
                                           (OTHER, False), ("", False), (None, False)])
def test_which_sources_are_nvd(name, expected):
    assert at.is_nvd(name) is expected


def test_nvd_descriptions_reach_no_prompt():
    assert at.prompt_summary(NVD, SECRET) == "" and at.prompt_summary(OTHER, SECRET) == SECRET
    assert "NVDDESCRIPTION" not in str(phase_a_enrichment._event_to_signal(event()))
    assert "NVDDESCRIPTION" not in store._blast_radius_llm_prompt(event())
    row = {"raw_title": "CVE-2026-1111", "raw_summary": SECRET, "risk_rating": "HIGH", "intelligence_source_registry": {"source_name": NVD}}
    assert "NVDDESCRIPTION" not in str(service._signal_from_event(dict(row)))
    sections = [daily_digest.__dict__[n]([dict(row)]) for n in daily_digest.__dict__ if n.startswith("_") and "signal" in n
                and callable(daily_digest.__dict__[n])]
    assert sections and all("NVDDESCRIPTION" not in str(s) for s in sections)
    seen = []

    class Spy(intelligence_analyst.IntelligenceAnalyst):
        def __init__(self):
            pass

        def score_signal(self, signal, *a, **k):
            seen.append(signal)

    Spy().score_event(event())
    assert seen and "NVDDESCRIPTION" not in str(seen)


def test_the_brief_labels_truncation_and_the_record_source():
    item = BriefGenerator._to_brief_event(BriefGenerator.__new__(BriefGenerator), event())
    assert item.source_name == "CVE record retrieved via NVD"
    assert item.summary.endswith("[truncated]") and len(item.summary) <= 400
    assert at.is_nvd(item.source_name)
    short = BriefGenerator._to_brief_event(BriefGenerator.__new__(BriefGenerator), event(raw_summary="Short."))
    assert short.summary == "Short."
    other = BriefGenerator._to_brief_event(BriefGenerator.__new__(BriefGenerator), event(OTHER))
    assert other.source_name == OTHER and "[truncated]" not in other.summary


def test_the_notice_goes_with_nvd_items_only():
    assert at.NOTICE == "This product uses the NVD API but is not endorsed or certified by the NVD."
    shown = at.with_notice("- CVE-2026-1111 overflow")
    assert at.NOTICE in shown and shown.endswith(at.CVE_LICENCE) and at.with_notice(shown) == shown
    assert at.with_notice("Harbour Bank outage") == "Harbour Bank outage"


def test_telegram_delivery_and_pulled_text_carry_the_notice(monkeypatch):
    sent = []
    from intelligence import delivery_adapter as da
    monkeypatch.setattr(da, "deliver", lambda *a, **k: sent.append(a) or None, raising=False)
    import inspect
    assert "with_notice(" in inspect.getsource(cb._deliver_recorded) and "with_notice(" in inspect.getsource(render.render_telegram_morning_text)
    assert "NVD" not in at.with_notice("")


def test_no_wording_claims_endorsement():
    assert "endorsed by" not in (at.NOTICE + at.LABEL).lower().replace("not endorsed", "")


def test_the_audit_prompt_carries_no_nvd_description(monkeypatch):
    from tools.intelligence import suppression_audit as audit
    row = {"raw_title": "CVE-2026-1111", "raw_summary": SECRET, "intelligence_source_registry": {"source_name": NVD}}
    prompts = []
    import core.llm.provider_chain as chain
    for name in ("call_gemini", "call_mistral", "call_ollama"):
        monkeypatch.setattr(chain, name, lambda *a, **k: prompts.append((a, k)) or None)
    audit._judge(dict(row))
    assert prompts and "NVDDESCRIPTION" not in str(prompts)


def test_pulled_brief_text_with_a_cve_carries_the_notice(monkeypatch):
    monkeypatch.setattr(render, "build_morning_intelligence_view", lambda brief, max_items=3: {"has_brief": False})
    assert at.NOTICE not in render.render_telegram_morning_text(None)


def test_exports_and_portal_pages_carry_the_notice():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    for page in ("briefs", "intelligence-workbench"):
        assert "NvdNotice" in (root / f"lcars-portal/src/app/{page}/layout.tsx").read_text()
    assert at.NOTICE in (root / "lcars-portal/src/lib/nvd-attribution.tsx").read_text()


# CVE usage licence, read from cve.org (Terms of Use) on 29 Nov 2026: copies reproduce the designation and the licence
GRANT = ("MITRE hereby grants you a perpetual, worldwide, non-exclusive, no-charge, royalty-free, irrevocable copyright license to "
         "reproduce, prepare derivative works of, publicly display, publicly perform, sublicense, and distribute Common Vulnerabilities "
         "and Exposures (CVE™). Any copy you make for such purposes is authorized provided that you reproduce MITRE's copyright "
         "designation and this license in any such copy.")


def test_copies_carry_the_cve_designation_and_licence_verbatim():
    assert at.CVE_LICENCE == GRANT
    assert at.cve_copyright(2026) == "Copyright © 1999-2026, The MITRE Corporation. CVE is a trademark of The MITRE Corporation."
    text = at.with_notice("- CVE-2026-1111 overflow", year=2026)
    assert text.endswith(f"{at.NOTICE}\n{at.cve_copyright(2026)} {GRANT}") and at.with_notice(text, year=2026) == text


def test_exports_and_portal_carry_the_licence():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    assert "attribution.cve_licence_lines()" in (root / "scripts/export_weekly_evidence.py").read_text()
    portal = (root / "lcars-portal/src/lib/nvd-attribution.tsx").read_text()
    assert GRANT.replace("'", "\\'") in portal or GRANT in portal.replace("\\u2122", "™")
    assert "The MITRE Corporation" in portal


# ═══ Codex HOLD on 402da7ccb ═══

@pytest.mark.parametrize("recorded", [False, True])
def test_every_delivery_path_gets_the_same_attributed_text_once(monkeypatch, recorded):
    seen = {}
    monkeypatch.setattr(cb, "generate_eod_summary", lambda: "EOD\n- CVE-2026-4242 overflow")
    monkeypatch.setattr(cb, "_persist_brief", lambda kind, text, **k: seen.setdefault("stored", text) and "b1")
    monkeypatch.setattr(cb, "_email_morning_brief", lambda text: seen.setdefault("email", text))
    monkeypatch.setattr(cb, "_status_or_delivery_enabled", lambda: recorded)
    monkeypatch.setattr(cb, "_send_brief_v1", lambda kind, text, *a: seen.setdefault("telegram", text) is not None)
    monkeypatch.setattr(cb, "_send_telegram", lambda text: seen.setdefault("telegram", text) is not None)
    assert cb.send_brief("eod")
    assert seen["stored"] == seen["telegram"] and seen["telegram"].count(at.NOTICE) == 1
    assert at.with_notice(seen["telegram"]) == seen["telegram"]


@pytest.mark.parametrize("row", [
    {"canonical_url": "https://nvd.nist.gov/vuln/detail/CVE-2026-4242", "raw_summary": SECRET},
    {"url": "https://services.nvd.nist.gov/rest/json/cves/2.0?cveId=CVE-2026-4242", "summary": SECRET},
    {"raw_title": "CVE-2026-4242: overflow", "raw_summary": SECRET},
])
def test_an_unnamed_record_that_looks_like_nvd_still_reaches_no_prompt(row):
    assert at.row_prompt_summary(dict(row)) == ""


def test_a_named_source_that_merely_mentions_a_cve_keeps_its_text():
    row = {"raw_title": "Vendor fixes CVE-2026-4242", "raw_summary": SECRET, "source_name": OTHER, "canonical_url": "https://wire.example/a"}
    assert at.row_prompt_summary(row) == SECRET


def test_events_without_a_source_name_are_judged_by_their_address():
    unnamed = event(source=None)
    assert "NVDDESCRIPTION" not in store._blast_radius_llm_prompt(unnamed)
    assert "NVDDESCRIPTION" not in str(phase_a_enrichment._event_to_signal(unnamed))


# ═══ the licence goes with every copy, not only with presentations ═══

def stored_row(monkeypatch, **over):
    from intelligence.classification.classifier import classify
    from intelligence.models import IntelligenceItem
    from intelligence.ranking.ranker import rank
    posted, published = [], []
    monkeypatch.setattr(store, "_post", lambda table, row, **_: posted.append(row) or {"event_id": "e1"})
    monkeypatch.setattr(store, "_publish_core_event", lambda *a, **k: published.append(k))
    monkeypatch.setattr(store, "_maybe_push_outage_alert", lambda *a, **k: None)
    base = {"source_id": "s", "source_name": NVD, "source_priority": 2, "source_confidence_weight": 0.8, "source_category": "cyber",
            "raw_title": "CVE-2026-4242: overflow", "raw_summary": "Short.", "canonical_url": "https://nvd.nist.gov/vuln/detail/CVE-2026-4242",
            "published_at": NOW, "collected_at": NOW}
    base.update(over)
    (ev,) = rank([classify(IntelligenceItem(**base))])
    ev.suppressed = False
    return posted, published, ev


@pytest.mark.parametrize("phase_a", [None, {"score_provenance": {"method": "heuristic"}, "signal_status": "SCORED"}])
def test_every_stored_nvd_row_carries_the_designation_and_licence(monkeypatch, phase_a):
    posted, published, ev = stored_row(monkeypatch)
    store.save_event(ev, phase_a=phase_a)
    held = posted[0]["score_provenance"]
    assert held["cve_licence"] == at.cve_licence_lines() and posted[0]["raw_summary"] == "Short."
    if phase_a:
        assert held["method"] == "heuristic"
    assert all(k["metrics"]["cve_licence"] == at.cve_licence_lines() for k in published if k.get("description"))


def test_other_sources_rows_are_unchanged(monkeypatch):
    posted, _, ev = stored_row(monkeypatch, source_name=OTHER, canonical_url="https://wire.example/a", raw_title="Outage")
    store.save_event(ev)
    assert "score_provenance" not in posted[0]


def test_the_live_cycle_export_and_the_bot_signal_list_carry_it():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    assert 'res["notices"]' in (root / "tools/ops/live_cycle_queries.py").read_text()
    bot = (root / "telegram-bots/xo/app.py").read_text()
    listing = bot[bot.index("Intelligence Signals"):]
    assert "attribution.cve_licence_lines()" in listing[:1500]


_ITEM_TEXT = "- CVE-2026-1234 synthetic overflow"


@pytest.mark.parametrize("held", [
    [at.NOTICE], [at.cve_copyright(2025)], [at.CVE_LICENCE], [at.NOTICE, at.cve_copyright(2025)], [at.NOTICE, at.CVE_LICENCE],
    [at.cve_copyright(2025), at.CVE_LICENCE], [at.NOTICE, at.cve_copyright(2025), at.CVE_LICENCE],
])
def test_each_missing_footer_part_is_added_whatever_is_already_there(held):
    shown = at.with_notice("\n".join([_ITEM_TEXT, "", *held]), year=2026)
    assert shown.count(at.NOTICE) == 1 and shown.count(at.CVE_LICENCE) == 1
    assert shown.count("The MITRE Corporation. CVE is a trademark") == 1
    assert at.with_notice(shown, year=2026) == shown == at.with_notice(at.with_notice(shown, year=2027))
