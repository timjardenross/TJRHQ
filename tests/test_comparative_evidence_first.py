"""Evidence-first lessons: single checked observations, composition by code, build-on and revision. All fixtures are invented."""
import json
from datetime import date, timedelta

import pytest

from intelligence import collection_permissions as permissions
from intelligence import comparative as cp
from intelligence import p3_delivery

TODAY = date(2026, 12, 7)
AUTHOR, CHECKER, SECOND = "AI author", "AI checker", "AI lesson checker"
URLS = {"Port": "https://example.org/port", "Rail": "https://example.net/rail", "Grid": "https://example.com/grid"}
PUBLISHERS = {"Port": "Example Port Board", "Rail": "Example Rail Institute", "Grid": "Example Grid Office"}


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("PDB_AGENT_DIR", str(tmp_path / "agent"))
    monkeypatch.setenv("PDB_JUDGEMENTS_DIR", str(tmp_path / "live"))
    monkeypatch.setenv("INTEL_INVESTIGATIONS_DIR", str(tmp_path / "cases"))
    monkeypatch.delenv("PDB_P3_COMPARATIVE_DIR", raising=False)
    monkeypatch.setenv(cp.FLAG, "1")
    monkeypatch.delenv(cp.FORMS_FLAG, raising=False)
    monkeypatch.delenv(permissions.ENV, raising=False)
    monkeypatch.setattr(permissions, "_registry", list)
    permissions.forget_registry()
    yield tmp_path
    permissions.forget_registry()


def sentence(subject, claim):
    return f"The invented report on {subject} says that {claim}"


def sources(home):
    out = {}
    for subject, url in URLS.items():
        path = home / f"{subject}.txt"
        if not path.exists():
            path.write_text("Invented source.\n")
        out[url] = str(path)
    return out


def observe(subject="Port", claim="the standby\n pump did not start.", *, home, result="pass", **over):
    draft = {"subject": subject, "aspect": "fallback_did_not_operate", "claim": " ".join(claim.split()), "kind": "observed_event",
             "stance": "supports", "outcome": "failure", "transferability": "not established", "source": PUBLISHERS[subject], "url": URLS[subject], "locator": "p.1",
             **over}
    if draft["kind"] not in cp.FACT_KINDS:
        draft["outcome"] = "none"
    (key,) = cp.import_observations({"observations": [draft]}, author=AUTHOR)
    sources(home)
    path = home / f"{subject}.txt"
    if sentence(subject, draft["claim"]) not in " ".join(path.read_text().split()):
        path.write_text(path.read_text() + sentence(subject, claim) + "\n")
    if result:
        verdict(key, home=home, result=result, anchor=sentence(subject, draft["claim"]))
    return key


def verdict(key, *, home, result="pass", by=CHECKER, anchor="", **over):
    entry = {"id": key, "result": result, "anchor": anchor, "note": "" if result == "pass" else "not in the source",
             "answers": dict.fromkeys(cp.OBSERVATION_QUESTIONS, True), **over}
    cp.check_observations({"checks": [entry]}, by=by, sources=sources(home))


def refresh(keys, home):
    """Source files grow as observations are added in these tests, so earlier ones are checked again against the final text."""
    held = {o["id"]: o for o in cp.observations()}
    for key in keys:
        verdict(key, home=home, anchor=sentence(held[key]["subject"], held[key]["claim"]))


def lesson(ids, **over):
    return cp.record_lesson({"question": "Does a standby show it will serve?", "lesson": "A standby is not shown to serve until tried.",
                             "conditions": "the standby covers the same failure.", "uncertainty": "Two invented cases.",
                             "observations": ids, **over}, author=AUTHOR, today=TODAY)


def judge(key, *, home, result="pass", by=SECOND, **over):
    entry = {"id": key, "result": result, "note": "" if result == "pass" else "overstated",
             "answers": dict.fromkeys(cp.LESSON_QUESTIONS, True), **over}
    cp.check_lessons({"checks": [entry]}, by=by, sources=sources(home))


def pair(home):
    ids = [observe("Port", home=home), observe("Rail", "the backup signal box stayed dark.", home=home, kind="audit_finding")]
    return ids


def passed(ids, home, **over):
    key = lesson(ids, **over)
    judge(key, home=home)
    return key


def status(key):
    return next(s for s in cp.lesson_status() if s["id"] == key)


@pytest.mark.parametrize("over, why", [
    ({"kind": "stated_capability", "outcome": "success"}, "only an observed event"),
    ({"kind": "stated_obligation", "outcome": "failure"}, "only an observed event"),
    ({"kind": "disputed", "outcome": "none"}, "states the dispute"),
    ({"dispute": "Another figure."}, "only a disputed one"),
    ({"aspect": "ports"}, "aspect is one of"),
    ({"source": "Guardian Australia"}, "excluded publisher"),
    ({"locator": ""}, "locator is required"),
    ({"anchor": "typed by the author"}, "unknown field"),
    ({"transferability": " "}, "transferability is required"),
    ({"safeguard": "x" * 301}, "safeguard is longer"),
])
def test_an_observation_that_overstates_its_kind_is_refused_and_nothing_is_recorded(over, why):
    good = {"subject": "Port", "aspect": "fallback_did_not_operate", "claim": "The pump did not start.", "kind": "observed_event",
            "stance": "supports", "outcome": "failure", "transferability": "not established", "source": "Example Port Board",
            "url": URLS["Port"], "locator": "p.1"}
    with pytest.raises(ValueError, match=why):
        cp.import_observations({"observations": [good, {**good, **over}]}, author=AUTHOR)
    assert cp.observations() == []


def test_a_pass_needs_another_checker_every_answer_and_a_quotation_found_in_the_source(home):
    key = observe(home=home, result=None)
    found = sentence("Port", "the standby pump did not start.")
    for over, why in (({"by": "ai AUTHOR"}, "not checked by its author"), ({"anchor": "words that are nowhere in that file"}, "does not occur"),
                      ({"anchor": "Invented source."}, "25 to 300"), ({"answers": {"stated": True}}, "every question"),
                      ({"result": "fail", "note": ""}, "says why")):
        with pytest.raises(ValueError, match=why):
            verdict(key, home=home, **{"anchor": found, **over})
    with pytest.raises(ValueError, match="no source text file"):
        cp.check_observations({"checks": [{"id": key, "result": "pass", "anchor": found,
                                           "answers": dict.fromkeys(cp.OBSERVATION_QUESTIONS, True)}]}, by=CHECKER, sources={})
    assert cp.observations()[0]["check"] == ""
    verdict(key, home=home, anchor=found)                            # the file breaks the line: whitespace does not matter
    checked = cp.observations()[0]["checked"]
    assert checked["anchor"] == found and len(checked["source_sha256"]) == 64


def test_code_composes_the_record_and_attaches_contrary_evidence_the_author_left_out(home):
    ids = pair(home)
    against = observe("Rail", "manual working kept some trains moving.", home=home, stance="contrary", outcome="success")
    disputed = observe("Port", "the outage lasted nine hours.", home=home, kind="disputed", outcome="none",
                       dispute="The operator gives two hours.")
    intended = observe("Port", "a mobile pump is meant to cover the gap.", home=home, kind="stated_capability", stance="limits")
    observe("Grid", "an unrelated subject also failed.", home=home, stance="contrary")
    observe("Port", "a claim that did not survive.", home=home, stance="contrary", result="fail")
    refresh([*ids, against, disputed, intended], home)
    key = passed(ids, home)
    got = next(x for x in cp.lessons() if x["id"] == key)
    assert got["observations"] == sorted([*ids, against, disputed, intended]) and got["strength"] == "plausible"
    assert "manual working" in " ".join(got["contrary_evidence"]) and "manual working" in " ".join(got["successes"])
    assert "intended capability, not observed use" in " ".join(got["contrary_evidence"])
    assert "operator gives two hours" in got["disputed"][0] and "nine hours" not in " ".join(got["failures"] + got["contrary_evidence"])
    assert "different kinds of evidence" in got["differences"][0] and "unrelated" not in json.dumps(got) and "survive" not in json.dumps(got)
    text = "\n".join(cp.weekly_lines(TODAY))
    assert text.count("AI-authored and AI-checked; not independently or human verified") == 2
    assert "Disputed:" in text and "manual working" in text and "The invented report on" not in text      # no quotation in an offer


def test_a_lesson_needs_passed_observations_a_fact_on_each_side_and_is_never_established(home):
    port, rail = pair(home)
    opinion = observe("Grid", "a reader thinks standbys are weak.", home=home, kind="opinion")
    unchecked = observe("Grid", "the spare line did not close.", home=home, result=None)
    for ids, why in (([port], "two subjects"), ([port, opinion], "no supporting observed event"), ([port, unchecked], "not a passed"),
                     ([port, "O-missing"], "not a passed")):
        with pytest.raises(ValueError, match=why):
            lesson(ids)
    with pytest.raises(ValueError, match="unknown field"):
        lesson([port, rail], similarities=["typed by the author"])
    with pytest.raises(ValueError, match="unknown field"):
        lesson([port, rail], strength="established")
    other = observe("Rail", "a change broke the points.", home=home, aspect="change_introduced_fault")
    with pytest.raises(ValueError, match="no aspect"):
        lesson([port, other])
    observe("Rail", "the box was tested the week before.", home=home, stance="contrary", result=None)
    with pytest.raises(ValueError, match="await a check"):
        lesson([port, rail])


def test_one_publisher_is_speculative_and_not_offered(home):
    ids = [observe("Port", home=home), observe("Rail", "the backup signal box stayed dark.", home=home, source="Example Port Board")]
    key = passed(ids, home)
    assert status(key)["strength"] == "speculative" and not status(key)["offerable"] and cp.weekly_item(TODAY) is None


def test_the_lesson_check_goes_back_to_the_originals(home):
    ids = pair(home)
    key = lesson(ids)
    assert cp.weekly_item(TODAY) is None
    for over, why in (({"by": AUTHOR}, "not checked by its author"), ({"by": CHECKER, "answers": {}}, "every question")):
        with pytest.raises(ValueError, match=why):
            judge(key, home=home, **over)
    (home / "Port.txt").write_text((home / "Port.txt").read_text() + "Edited later.\n")
    with pytest.raises(ValueError, match="not the one it was checked against"):
        judge(key, home=home)
    refresh(ids, home)
    judge(key, home=home)
    assert status(key)["offerable"]


def test_new_contrary_evidence_suspends_a_lesson_and_a_failed_revision_cannot_remove_it(home):
    ids = pair(home)
    against = observe("Rail", "manual working kept some trains moving.", home=home, stance="contrary")
    refresh(ids, home)
    key = passed(ids, home)
    assert status(key)["offerable"]
    # rewriting the contrary observation as support, and failing that check, leaves the original in force
    observe("Rail", "manual working was irrelevant.", home=home, revises=against, result="fail")
    assert status(key)["offerable"]
    relabel = observe("Rail", "manual working was part of the standby.", home=home, revises=against, result=None)
    with pytest.raises(ValueError, match="await a check"):
        lesson(ids)
    verdict(relabel, home=home, result="fail", anchor="")
    assert status(key)["offerable"]
    later = observe("Port", "the pump started on the second try.", home=home, stance="limits", result=None)
    assert "await a check" in status(key)["why_not"]
    verdict(later, home=home, anchor=sentence("Port", "the pump started on the second try."))
    assert "changed since it was written" in status(key)["why_not"] and cp.weekly_item(TODAY) is None


def test_follow_ons_stand_only_while_their_parent_does_and_history_is_kept(home):
    ids = pair(home)
    grid = observe("Grid", "staff could not reach each other.", home=home, aspect="common_enabling_service")
    with pytest.raises(ValueError, match="currently passed"):
        lesson([*ids, grid], parent=lesson(ids))
    parent = passed(ids, home)
    with pytest.raises(ValueError, match="parent does not have"):
        lesson(ids, parent=parent)
    child = passed([*ids, grid], home, parent=parent, lesson="Ask the same of the means of recovery.")
    assert status(child)["offerable"]
    judge(parent, home=home, result="fail")
    assert "not passed" in status(child)["why_not"]
    with pytest.raises(ValueError, match="currently passed"):
        lesson([*ids, grid], parent=parent)
    judge(parent, home=home)
    assert status(child)["offerable"]
    revised = passed(ids, home, revises=parent, lesson="A standby is untested until it has served.")
    assert status(revised)["offerable"] and status(parent)["revised_by"] == revised and "revised by" in status(child)["why_not"]
    with pytest.raises(ValueError, match="unrevised"):
        lesson(ids, revises=parent)
    again = passed([*ids, grid], home, parent=revised, revises=child)
    assert status(again)["offerable"] and status(again)["revises"] == child and len(cp.lessons()) == 5


def test_a_revised_observation_withdraws_the_lesson_resting_on_it(home):
    ids = pair(home)
    key = passed(ids, home)
    observe("Port", "one of two standby pumps did not start.", home=home, revises=ids[0], result=None)
    assert "not a passed, current observation" in status(key)["why_not"]


def test_an_offered_lesson_that_fails_the_same_day_is_not_shown_again_and_the_brief_path_carries_the_label(home, monkeypatch):
    key = passed(pair(home), home)
    brief = p3_delivery.morning_additions("<b>BRIEF</b>\n• invented line\n", TODAY)
    assert cp.LABEL in brief and f"skip {key}" in brief and cp.weekly_item(TODAY)["item"] == key
    judge(key, home=home, result="fail")
    assert cp.weekly_item(TODAY) is None and cp.weekly_lines(TODAY) is None


def test_forms_flag_offers_the_same_lesson_and_with_the_flag_off_nothing(home, monkeypatch):
    key = passed(pair(home), home)
    monkeypatch.delenv(cp.FLAG)
    assert cp.weekly_lines(TODAY) is None
    monkeypatch.setenv(cp.FLAG, "1")
    monkeypatch.setenv(cp.FORMS_FLAG, "1")
    offer = cp.weekly_item(TODAY + timedelta(days=7))
    assert offer["item"] == key and offer["kind"] == "lesson"


def test_author_and_checker_work_from_files(home, capsys):
    sheet = home / "author.json"
    assert cp.main(["observations", "worksheet", str(sheet)]) == 0
    assert cp.main(["observations", "worksheet", str(sheet)]) == 2                                  # never overwritten
    body = json.loads(sheet.read_text())
    body["observations"] = [{"subject": s, "aspect": "fallback_did_not_operate", "claim": "The standby did not serve.",
                             "kind": "audit_finding", "stance": "supports", "transferability": "not established",
                             "source": PUBLISHERS[s], "url": URLS[s], "locator": "p.2"}
                            for s in ("Port", "Rail")]
    sheet.write_text(json.dumps(body))
    assert cp.main(["observations", "import", str(sheet), "--author", AUTHOR]) == 0
    mapping = home / "map.json"
    mapping.write_text(json.dumps(sources(home)))
    for s in ("Port", "Rail"):
        (home / f"{s}.txt").write_text(f"Invented finding: the standby at {s} did not serve.\n")
    queue = home / "queue.json"
    assert cp.main(["observations", "queue", str(queue)]) == 0
    form = json.loads(queue.read_text())
    for entry in form["checks"]:
        entry.update(result="pass", anchor=f"the standby at {entry['observation']['subject']} did not serve",
                     answers=dict.fromkeys(form["questions"], True))
    queue.write_text(json.dumps(form))
    assert cp.main(["observations", "check", str(queue), "--by", CHECKER, "--sources", str(mapping)]) == 0
    draft = home / "lesson.json"
    draft.write_text(json.dumps({"question": "q", "lesson": "l", "conditions": "c", "uncertainty": "u",
                                 "observations": [o["id"] for o in cp.observations()]}))
    assert cp.main(["lessons", "record", str(draft), "--author", AUTHOR]) == 0
    out = home / "lesson-queue.json"
    assert cp.main(["lessons", "queue", str(out)]) == 0
    form = json.loads(out.read_text())
    (entry,) = form["checks"]
    assert entry["cannot_pass_because"] == "" and all(o["anchor"] for o in entry["observations"])
    entry.update(result="pass", answers=dict.fromkeys(form["questions"], True))
    out.write_text(json.dumps(form))
    assert cp.main(["lessons", "check", str(out), "--by", SECOND, "--sources", str(mapping)]) == 0
    capsys.readouterr()
    assert cp.main(["lessons", "status"]) == 0 and json.loads(capsys.readouterr().out)[0]["offerable"] is True
    assert cp.main(["observations", "list"]) == 0


SAFEGUARD = "a monthly start test would have shown the fault."


def test_a_safeguard_needs_its_own_quotation_from_the_source(home):
    key = observe(home=home, result=None, safeguard=SAFEGUARD, transferability="One invented port only.")
    found = sentence("Port", "the standby pump did not start.")
    named = sentence("Port", SAFEGUARD)
    (home / "Port.txt").write_text((home / "Port.txt").read_text() + named + "\n")
    (entry,) = cp.observation_queue()["checks"]
    assert entry["safeguard_anchor"] == "" and entry["observation"]["transferability"] == "One invented port only."
    for over, why in (({}, "safeguard_anchor is a quotation"), ({"safeguard_anchor": "words that are nowhere in that file"},
                      "safeguard_anchor does not occur"), ({"safeguard_anchor": named, "answers": dict.fromkeys(
                          [q for q in cp.OBSERVATION_QUESTIONS if q != "safeguard"], True)}, "every question")):
        with pytest.raises(ValueError, match=why):
            verdict(key, home=home, anchor=found, **over)
    verdict(key, home=home, anchor=found, safeguard_anchor=named)
    assert cp.observations()[0]["checked"]["safeguard_anchor"] == named


def guarded(home, subject="Port", claim="a start test was added afterwards.", safeguard=SAFEGUARD, **over):
    key = observe(subject, claim, home=home, result=None, safeguard=safeguard, **over)
    path = home / f"{subject}.txt"
    path.write_text(path.read_text() + sentence(subject, safeguard) + "\n")
    return key


def pass_guarded(key, home):
    o = next(x for x in cp.observations() if x["id"] == key)
    verdict(key, home=home, anchor=sentence(o["subject"], o["claim"]), safeguard_anchor=sentence(o["subject"], o["safeguard"]))


def test_a_lesson_carries_the_safeguards_of_its_subjects_though_the_author_did_not_name_them(home):
    ids = pair(home)
    extra = guarded(home, aspect="change_control", transferability="Pumps of this invented type only.")
    with pytest.raises(ValueError, match="await a check"):
        lesson(ids)
    pass_guarded(extra, home)
    refresh(ids, home)
    key = passed(ids, home)
    got = next(x for x in cp.lessons() if x["id"] == key)
    assert extra in got["observations"] and extra not in got["cited"]
    assert "monthly start test" in got["safeguards"][0] and "start test was added" not in " ".join(got["differences"] + got["similarities"])
    text = "\n".join(cp.weekly_lines(TODAY))
    assert "Safeguards the sources name: Port: a monthly start test" in text and "Pumps of this invented type only." in text
    later = guarded(home, "Rail", "a drill was added afterwards.", "a drill would have limited it.")
    pass_guarded(later, home)
    assert "changed since it was written" in status(key)["why_not"]
    assert "as one whole" in cp.LESSON_QUESTIONS["contrary"]


def test_narrow_observations_are_retained_knowledge_with_no_lesson_and_nothing_is_offered(home, monkeypatch, capsys):
    held = guarded(home, transferability="One invented port only.")
    pass_guarded(held, home)
    against = observe("Port", "manual pumping covered part of the load.", home=home, stance="contrary", outcome="none")
    disputed = observe("Port", "the outage lasted nine hours.", home=home, kind="disputed", dispute="Another figure is two.")
    rail = observe("Rail", "the backup signal box stayed dark.", home=home)
    failed = observe("Grid", "a claim that did not survive.", home=home, result="fail")
    newer = observe("Rail", "one of two backup boxes stayed dark.", home=home, revises=rail)
    waiting = observe("Grid", "the spare line did not close.", home=home, result=None)
    before = cp.store().records()
    assert cp.main(["knowledge"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["label"] == "AI-authored and AI-checked; not independently or human verified"
    port, _rail = out["subjects"]
    group = port["aspects"]["fallback_did_not_operate"]
    assert [x["id"] for x in group["supporting"]] == [held] and [x["id"] for x in group["contrary_or_limiting"]] == [against]
    assert group["disputed"][0]["id"] == disputed and group["disputed"][0]["dispute"] == "Another figure is two."
    assert group["safeguards"][0]["safeguard"] == SAFEGUARD
    first = group["supporting"][0]
    assert first["status"] == "observed event" and first["transferability"] == "One invented port only."
    assert first["provenance"]["url"] == URLS["Port"] and first["provenance"]["checked_by"] == CHECKER
    shown = json.dumps(out["subjects"])
    assert newer in shown and rail not in shown and failed not in shown and waiting not in shown
    assert out["awaiting_check"] == [{"id": waiting, "subject": "Grid", "revises": ""}] and "The invented report on" not in json.dumps(out)
    # holding them offers nothing and requires no lesson, in either form of the weekly item
    assert cp.weekly_item(TODAY) is None and cp.weekly_lines(TODAY) is None
    monkeypatch.setenv(cp.FORMS_FLAG, "1")
    assert cp.weekly_item(TODAY) is None and cp.lessons() == [] and cp.store().records() == before


def test_rows_recorded_before_these_fields_stay_readable_and_say_so(home):
    old = {"type": "observation", "aspect": "fallback_did_not_operate", "kind": "observed_event", "stance": "supports",
           "outcome": "failure", "locator": "p.1", "author": AUTHOR}
    rows = [{**old, "id": f"O-old{s}", "subject": s, "claim": "An invented standby did not serve.", "source": PUBLISHERS[s],
             "url": URLS[s]} for s in ("Port", "Rail")]
    cp.store().append([*rows, *({"type": "evidence_check", "id": r["id"], "result": "pass", "by": CHECKER, "note": ""} for r in rows)])
    shown = cp.knowledge()["subjects"][0]["aspects"]["fallback_did_not_operate"]
    assert shown["supporting"][0]["transferability"] == cp.NOT_RECORDED and shown["safeguards"] == []
    made = cp.compose(["O-oldPort", "O-oldRail"], {o["id"]: o for o in cp.observations()})
    earlier = {k: v for k, v in made.items() if k not in ("safeguards", "transferability")}
    cp.store().append([{**earlier, "type": "lesson", "id": "L-old", "cited": made["observations"], "parent": "", "revises": "",
                        "question": "q", "lesson": "l", "conditions": "c", "uncertainty": "u", "author": AUTHOR,
                        "run_date": TODAY.isoformat()}])
    assert cp.lesson_queue()["checks"][0]["cannot_pass_because"] == ""
    cp.store().append([{"type": "evidence_check", "id": "L-old", "result": "pass", "by": SECOND, "note": ""}])
    assert status("L-old")["offerable"] and "Safeguards" not in "\n".join(cp.weekly_lines(TODAY))
