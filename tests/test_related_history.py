"""Related history from delivered editions: bounded, evidence-linked, and never resurfacing material that adds nothing (synthetic)."""
from datetime import date

from intelligence import related_history as rh
from intelligence.brief import significance_edition as se

TODAY = date(2026, 12, 8)


def _rows():
    return [
        {"brief_date": "2026-12-05", "brief_type": "morning",
         "brief_text": "<b>PRIORITY</b>\n- [Strategic · cyber] Harbourline telecom outage disrupts payments network (Example News; news report) [aaaa1111]\n"
                       "- short [bbbb2222]\nno reference on this line about harbourline telecom outage payments"},
        {"brief_date": "2026-12-07", "brief_type": "eod",
         "brief_text": "• Harbourline telecom outage disrupts payments network, restoration under way #aaaa1112"},
        {"brief_date": "2026-11-01", "brief_type": "morning",          # outside the lookback
         "brief_text": "- [World · energy] Northgate refinery fire halts fuel exports [cccc3333]"},
        {"brief_date": "2026-12-08", "brief_type": "morning",
         "brief_text": "- [World · energy] Kestrel pipeline maintenance announced for western corridor [dddd4444]"},
    ]


def test_published_keeps_referenced_items_within_lookback_only():
    pub = rh.published(_rows(), TODAY)
    refs = {p.ref for p in pub}
    assert refs == {"aaaa1111", "aaaa1112", "dddd4444"}            # too-short line, unreferenced line and old edition left out
    assert all("[" not in p.text and "(" not in p.text for p in pub)


def test_new_evidence_develops_and_cites_bounded_refs():
    pub = rh.published(_rows(), TODAY)
    lk = rh.link("eeee5555-x", "Harbourline telecom outage disrupts payments network for 40,000 customers", "", "Other Wire", pub, TODAY)
    assert lk and lk.develops and lk.relation == "new evidence"
    assert lk.first_day == date(2026, 12, 5) and lk.last_day == date(2026, 12, 7) and lk.editions == 2
    assert lk.refs[0] == "aaaa1112" and len(lk.refs) <= rh.MOST_REFS
    line = rh.history_line(lk, TODAY)
    assert "first reported here 5 Dec" in line and "[aaaa1112, aaaa1111]" in line


def test_repeat_is_continuing_and_has_no_reader_line():
    pub = rh.published(_rows(), TODAY)
    lk = rh.link("ffff6666-x", "Harbourline telecom outage disrupts payments network", "", "Other Wire", pub, TODAY)
    assert lk and lk.continuing and rh.history_line(lk, TODAY) == ""
    same = rh.link("aaaa1111-full-id", "anything at all", "", "", pub, TODAY)
    assert same.relation == "duplicate"


def test_one_shared_word_is_not_history():
    pub = rh.published(_rows(), TODAY)
    assert rh.link("gggg7777-x", "Harbourline annual report published", "", "", pub, TODAY) is None


def test_evening_sees_this_morning():
    pub = rh.published(_rows(), TODAY)
    lk = rh.link("hhhh8888-x", "Kestrel pipeline maintenance for western corridor suspended", "", "Regulator", pub, TODAY)
    assert lk and lk.develops and "this morning" in rh.history_line(lk, TODAY)


def test_contradiction_is_named_and_not_reconciled():
    pub = rh.published(_rows(), TODAY)
    lk = rh.link("iiii9999-x", "Harbourline denies telecom outage disrupts payments network", "", "Harbourline", pub, TODAY)
    assert lk.relation == "contradiction" and "not reconciled" in rh.history_line(lk, TODAY)


def _cand(ref, title):
    return se.Candidate(ref=ref, title=title, summary="", source="Example", layer="strategic", domain="cyber", kind="news",
                        collected_at="2026-12-08T05:00:00+00:00")


def test_build_folds_repeats_and_annotates_developments():
    pub = rh.published(_rows(), TODAY)
    repeat = _cand("ffff6666-a", "Harbourline telecom outage disrupts payments network")
    develops = _cand("eeee5555-a", "Harbourline telecom outage disrupts payments network for 40,000 customers")
    fresh = _cand("jjjj0000-a", "Unrelated satellite launch schedule revised")
    sections = se.build([], set(), regulation=[repeat, develops, fresh], incidents=[], pirs=None, records=[], today=TODAY,
                        domains={}, history=pub)
    body = "\n".join(sections[0][1])
    assert "[eeee5555]" in body and "first reported here 5 Dec" in body
    assert "[ffff6666]" not in body                                   # repeat folded, counted once
    assert rh.CRITERION in body
    plain = se.build([], set(), regulation=[_cand("ffff6666-a", repeat.title)], incidents=[], pirs=None, records=[], today=TODAY,
                     domains={})
    assert "[ffff6666]" in "\n".join(plain[0][1])                    # without history nothing changes


def test_flag_default_off():
    assert not rh.enabled({})
    assert rh.enabled({rh.FLAG: "1"})
