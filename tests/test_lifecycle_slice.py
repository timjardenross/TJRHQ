"""The vertical slice runs end to end with a stub in place of the model: selection, rights, Understand, Reason, Synthesise and a labelled
local draft. Synthetic events only; no model call."""
import json
import os
import stat
from datetime import date

import pytest

from intelligence.brief import significance_edition as se
from tools.intelligence import lifecycle_slice as ls

FULL = (set(), {})


@pytest.fixture(autouse=True)
def _rights(monkeypatch):
    monkeypatch.setattr(se, "current_rights", lambda: FULL)


def events():
    return [{"id": f"{i:08d}-0000-0000-0000-000000000000", "source": "UK Foreign Office", "source_id": "", "url": f"https://x/{i}",
             "title": t, "summary": "", "collected_at": "2026-12-04T10:00:00+00:00"} for i, t in enumerate(
        ["Minister announces sanctions on shipping network after tanker attack", "Foreign Office warns of travel restrictions in the region"], 1)]


def _data(prompt):
    return [json.loads(x.split("|", 1)[1]) for x in prompt.splitlines() if "|{" in x and x.split("|", 1)[0].isalnum()]


def stub(prompt, schema):
    props = schema["properties"]
    rows = _data(prompt)
    if "facts" in props:
        title = rows[0]["title"]
        return {"abstain": False, "abstain_reason": "", "development": title, "facts": [{"text": title, "refs": ["r1"]}],
                "what_is_new": {"relation": "new", "statement": "The report adds this to the picture.", "history_refs": []}, "consequence": None,
                "exposure": {"australia": "none_stated", "via": "", "statement": ""}, "requirements": [], "open_questions": ["What follows?"],
                "significance": "notable", "significance_reason": "A stated action by an official body.", "confidence": "moderate",
                "confidence_reason": "One official source."}
    if "judgements" in props:
        return {"indicator_outcomes": [], "standing_reviews": [], "judgements": [], "abstentions": [{"topic": "all", "reason": "Single reports; nothing yet to judge."}]}
    first = next(r for r in rows if "development" in r)
    return {"bottom_line": [{"text": first["development"], "basis": [first["id"]]}], "developments": [], "connections": [], "emerging": [],
            "watch": [], "gaps": []}


def test_journey_completes_and_writes_a_labelled_local_draft(tmp_path):
    out = tmp_path / "run"
    rep = ls.run(events(), model="stub", items=2, out=out, rights=FULL, stub=stub, as_of=date(2026, 12, 5))
    assert rep["complete_journey"] and rep["published_draft"], rep
    assert rep["stages"]["understand"]["usable"] >= 1 and rep["stages"]["reason"]["usable"] == 1 and rep["stages"]["synthesise"]["usable"] == 1
    text = (out / "publication-draft.txt").read_text()
    assert ls.DRAFT_LABEL in text and "F1" in text
    assert stat.S_IMODE(os.stat(out).st_mode) == 0o700 and stat.S_IMODE(os.stat(out / "publication-draft.txt").st_mode) == 0o600
    assert "Minister" not in json.dumps(rep), "console report holds counts only"


def test_a_headline_only_source_reaches_the_model_without_its_summary(tmp_path):
    seen = []

    def spy(prompt, schema):
        seen.append(prompt)
        return stub(prompt, schema)
    evs = [{**e, "summary": "Restricted summary wording"} for e in events()]
    ls.run(evs, model="stub", items=2, out=tmp_path / "r", rights=(set(), {"uk foreign office": "metadata+ai"}), stub=spy, as_of=date(2026, 12, 5))
    assert seen and all("Restricted summary wording" not in p for p in seen)


def test_a_paused_source_never_reaches_a_model(tmp_path):
    seen = []
    rep = ls.run(events(), model="stub", items=2, out=tmp_path / "r", rights=({"uk foreign office"}, {}), stub=lambda p, s: seen.append(p), as_of=date(2026, 12, 5))
    assert not seen and not rep["complete_journey"]


def test_an_unusable_reply_does_not_flow_on(tmp_path):
    def bad(prompt, schema):
        r = stub(prompt, schema)
        if "facts" in schema["properties"]:
            r["facts"] = [{"text": "A tanker strike forced all shipping to halt.", "refs": ["r1"]}]
            r["development"] = "A tanker strike forced all shipping to halt."
        return r
    rep = ls.run(events(), model="stub", items=2, out=tmp_path / "r", rights=FULL, stub=bad, as_of=date(2026, 12, 5))
    assert rep["stages"]["understand"]["usable"] == 0 and not rep["published_draft"]


def test_standing_records_are_reviewed_and_the_full_draft_has_every_section(tmp_path):
    def reasoning(prompt, schema):
        return {"indicator_outcomes": [], "standing_reviews": [{"id": "J-1", "review": "no_new_evidence", "basis": [], "why": "Nothing today bears on it."}],
                "judgements": [], "abstentions": [{"topic": "all", "reason": "Single reports."}]}

    def both(prompt, schema):
        return reasoning(prompt, schema) if "judgements" in schema["properties"] else stub(prompt, schema)
    standing = [{"id": "J-1", "area": "sector", "assessment": "Payment settlement may stay resilient.", "confidence": "moderate", "indicators": []}]
    out = tmp_path / "r"
    rep = ls.run(events(), model="stub", items=2, out=out, rights=FULL, stub=both, as_of=date(2026, 12, 5), standing=standing, edition="evening")
    assert rep["complete_journey"], rep
    text = (out / "publication-draft.txt").read_text()
    assert "STANDING ASSESSMENTS" in text and "J-1: no_new_evidence" in text and "GAPS AND LIMITS" in text
