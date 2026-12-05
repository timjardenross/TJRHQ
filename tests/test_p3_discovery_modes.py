"""Directed, adjacent and open discovery over held items, its gaps, and the agenda around it. All fixtures are invented."""
import json
import re
from datetime import date

import pytest

from intelligence import agenda
from intelligence import collection_permissions as permissions
from intelligence import discovery_selection as ds

TODAY = date(2026, 12, 4)


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("PDB_AGENT_DIR", str(tmp_path / "agent"))
    monkeypatch.setenv("PDB_JUDGEMENTS_DIR", str(tmp_path / "live"))
    monkeypatch.setenv("INTEL_INVESTIGATIONS_DIR", str(tmp_path / "cases"))
    monkeypatch.setenv(ds.DISCOVERY_FLAG, "1")
    monkeypatch.delenv(permissions.ENV, raising=False)
    monkeypatch.setattr(permissions, "_registry", list)
    permissions.forget_registry()
    yield tmp_path
    permissions.forget_registry()


def row(title, source="Example Wire", at="2026-12-03T00:00:00+00:00", **more):
    return {"title": title, "source": source, "url": "https://example.org/" + re.sub(r"\W+", "-", title.lower()), "published_at": at,
            **more}


ROWS = [
    row("Example Bank cyberattack disrupts card transactions", "Example Cyber Wire"),
    row("Navy shadows invented shadow fleet tanker", "Example Maritime"),
    row("Study of antimicrobial resistance finds a rising trend", "Example Health Journal"),
    row("Package registry changes its signing keys", "Example Developer Blog"),
    row("Archaeologists find how a medieval grain market recovered", "Example Archive"),
    row("Researchers show how octopus colonies share tools", "Example Science"),
    row("Register now for our annual webinar on research", "Example Science"),
]


def titles(result, mode):
    return [x["title"] for x in result[mode]]


def test_three_modes_reach_subjects_well_beyond_resilience():
    out = ds.discover(ROWS)
    assert "Example Bank cyberattack disrupts card transactions" in titles(out, "directed")
    assert {x["domain"] for x in out["directed"]} >= {"geopolitics", "health"}
    assert titles(out, "adjacent") == ["Package registry changes its signing keys"]
    assert {"Archaeologists find how a medieval grain market recovered", "Researchers show how octopus colonies share tools"} <= set(
        titles(out, "open"))
    assert not any("webinar" in t for mode in ("directed", "adjacent", "open") for t in titles(out, mode))
    assert next(x for x in out["directed"] if x["domain"] == "health")["ties"] == ["Q-HEA-1"]


def test_significance_is_words_on_every_dimension_with_no_score():
    out = ds.discover(ROWS)
    for lead in out["directed"] + out["adjacent"] + out["open"]:
        assert tuple(lead["significance"]) == ds.DIMENSIONS
        assert all(isinstance(v, str) and v for v in lead["significance"].values())
        assert "score" not in json.dumps(lead).lower()
    bank = next(x for x in out["directed"] if "Bank" in x["title"])
    assert "effect is not established" in bank["significance"]["consequence"]
    assert bank["significance"]["transferability"].startswith("not assessed")
    assert "breadth only" in out["open"][0]["significance"]["relevance"]


def test_copies_are_counted_and_never_called_corroboration_and_a_single_source_is_kept():
    copies = [row("Example Bank cyberattack disrupts card transactions", s) for s in ("Wire One", "Wire Two")]
    out = ds.discover(copies)
    assert out["counts"]["items"] == 1 and out["directed"][0]["publishers"] == 2
    assert "independence is not established" in out["directed"][0]["corroboration"]
    assert "not corroborated" in ds.discover(copies[:1])["directed"][0]["corroboration"]


def test_caps_are_not_quotas_and_nothing_matching_nothing_gives_nothing():
    quiet = ds.discover([row("Quarterly gardening roundup")])
    assert quiet["directed"] == quiet["adjacent"] == quiet["open"] == []
    many = [row(f"Invented sanctions notice number {n} on a different firm", f"Source {n % 2}") for n in range(30)]
    assert len(ds.discover(many)["directed"]) == 4                      # two sources, never more than two places each


def test_gaps_name_what_is_not_held_and_what_was_filtered_or_not_delivered():
    rows = [*ROWS, row("Invented grid operator reports blackout in capital", suppressed=True),
            row("Invented payment system outage halts transfers", "Example Cyber Wire", disposition="ARCHIVE", event_type="payments_disruption")]
    out = ds.discover(rows, delivered="Navy shadows invented shadow fleet tanker")["gaps"]
    missing = {x["id"] for x in out["requirements_without_evidence"]}
    assert "Q-SOC-1" in missing and "B4" not in missing
    assert "economics" in out["domains_not_collected"] and "history" not in out["domains_not_collected"]
    why = {p["title"]: p["why"] for p in out["possible_misses"]}
    assert why["Invented grid operator reports blackout in capital"] == "filtered out at collection or triage"
    assert why["Invented payment system outage halts transfers"] == "filtered out at collection or triage"
    assert why["Example Bank cyberattack disrupts card transactions"] == "severe wording, not in the delivered text given"
    assert out["declared_source_gaps"] and "not evidence" in out["note"]


def test_the_barred_publisher_never_appears():
    barred = {"title": "Cyberattack on Invented Bank disrupts payments", "source": "Guardian Australia",
              "url": "https://www.theguardian.com/x"}
    assert ds.discover([barred])["counts"]["items"] == 0


def test_a_declined_question_is_not_used_and_the_agenda_shows_the_rest_as_unapproved(monkeypatch):
    found = [x for x in agenda.entries(TODAY) if x["kind"] == "strategic"]
    assert len(found) >= 8 and {x["status"] for x in found} == {"unapproved"} and {x["origin"] for x in found} == {"ai"}
    agenda.decide("Q-HEA-1", "decline", by="Invented Reader", today=TODAY)
    assert "Q-HEA-1" not in {x["id"] for x in agenda.entries(TODAY)}
    path = agenda.route.agent_dir() / "items.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r) for r in ROWS))
    out = agenda.discover_file(path)
    assert "Q-HEA-1" not in json.dumps(out["directed"])
    assert agenda.lines(TODAY) is None                                   # the brief's agenda section is not filled by these
    monkeypatch.delenv(ds.DISCOVERY_FLAG)
    assert not [x for x in agenda.entries(TODAY) if x["kind"] == "strategic"]


def test_command_is_refused_with_the_flag_off_and_prints_with_it_on(home, monkeypatch, capsys):
    path = home / "items.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in ROWS))
    assert agenda.main(["discover", str(path)]) == 0
    assert "DIRECTED" in capsys.readouterr().out
    monkeypatch.delenv(ds.DISCOVERY_FLAG)
    assert agenda.main(["discover", str(path)]) == 2


def test_the_question_file_is_well_formed_and_a_bad_one_is_refused(tmp_path):
    cfg = ds.discovery_config()
    assert {q["domain"] for q in cfg["strategic_questions"]} >= set(cfg["domains"])
    bad = tmp_path / "q.json"
    bad.write_text(json.dumps({"domains": ["science"], "strategic_questions": [{"id": "Q", "domain": "science", "question": "?"}]}))
    with pytest.raises(ValueError):
        ds.discovery_config(bad)


def test_routine_filtered_entries_are_counted_not_listed_as_misses():
    rows = [{"title": f"CVE-2026-{n} widget service outage vulnerability", "source": "Example Catalogue", "suppressed": True} for n in range(5)]
    found = ds.discover(rows)["gaps"]
    assert found["possible_misses"] == [] and found["routine_filtered_by_source"] == {"Example Catalogue": 5}


@pytest.mark.parametrize("title, summary, tied", [
    ("Hazmat Incident — KENNINGTON", "Status: Responding | Agency: CFA | Municipality: Greater Bendigo", False),
    ("Road incident closes lanes", "Crews are on scene in the City of Bendigo.", False),
    ("Bendigo Bank app outage", "Customers cannot log in.", True),
    ("Greater Bendigo branch incident at Bendigo Bank", "Municipality: Greater Bendigo", True),
])
def test_a_name_stated_as_an_area_is_not_read_as_an_institution(title, summary, tied):
    from intelligence import discovery_selection as ds
    from intelligence import requirements as pir

    view = ds.matching_view({"title": title, "summary": summary})
    b1 = [p for p in pir.load_pirs() if p["id"] == "B1"]
    assert bool(pir.tag_item(view, b1).strong_matches) is tied
