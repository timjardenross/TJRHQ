from datetime import date

from intelligence import judgement_brief as jb
from intelligence import judgements as jd
from intelligence.brief import significance_edition as se

DAY = date(2026, 12, 4)


def _judgement(jid, **extra):
    return {"type": "judgement", "id": jid, "run_date": "2026-12-04", "first_issued": "2026-12-04", "review_by": "2026-12-20",
            "area": next(iter(jd.AREAS)), "assessment": f"Assessment {jid}.", "confidence": "moderate", "change": "new",
            "facts": [], "evidence": [], "reasoning": "r", "implications": "i", "competing_explanation": "c", "uncertainty": "u",
            "key_assumption": "k", "australian_relevance": "a", "confidence_basis": "b", "connection": None, **extra}


ROWS = [_judgement("J-PASS"), {"type": "review", "id": "J-PASS", "facts": "pass", "reasoning": "pass", "at": "2026-12-04T06:40:00+11:00"},
        _judgement("J-FAIL"), {"type": "review", "id": "J-FAIL", "facts": "fail", "reasoning": "pass", "at": "2026-12-04T06:40:00+11:00"},
        _judgement("J-DRAFT")]


def test_flag_is_ignored_for_the_production_register(monkeypatch):
    monkeypatch.setenv(jd.DEV_DRAFTS_FLAG, "1")
    monkeypatch.setenv("PDB_JUDGEMENTS_DIR", "/var/lib/tjrhq/judgements")
    assert not jd.dev_drafts_allowed()
    monkeypatch.delenv("PDB_JUDGEMENTS_DIR")
    assert not jd.dev_drafts_allowed()


def test_off_by_default_only_reviewed_judgements_reach_the_edition(monkeypatch, tmp_path):
    monkeypatch.delenv(jd.DEV_DRAFTS_FLAG, raising=False)
    monkeypatch.setenv("PDB_JUDGEMENTS_DIR", str(tmp_path))
    assert [j["id"] for j in se.standing_records(ROWS, DAY, kind="judgement")] == ["J-PASS"]


def test_development_replay_shows_unreviewed_drafts_labelled_and_never_failed_ones(monkeypatch, tmp_path):
    monkeypatch.setenv(jd.DEV_DRAFTS_FLAG, "1")
    monkeypatch.setenv("PDB_JUDGEMENTS_DIR", str(tmp_path))
    recs = se.standing_records(ROWS, DAY, kind="judgement")
    assert sorted(j["id"] for j in recs) == ["J-DRAFT", "J-PASS"]
    draft = next(j for j in recs if j["id"] == "J-DRAFT")
    assert jd.DEV_DRAFT_LABEL in se._record_label(draft)
    register = jd.Register(str(tmp_path))
    register.append([*ROWS, {"type": "run", "run_date": "2026-12-04", "status": "ok", "outcome": "issued",
                             "issued": ["J-PASS", "J-DRAFT"]}])
    text = "\n".join(jb.section_lines(DAY, register))
    assert "J-DRAFT" in text and jd.DEV_DRAFT_LABEL in text and "J-FAIL" not in text.split("withheld")[0]
    assert "claim checks only" in text
