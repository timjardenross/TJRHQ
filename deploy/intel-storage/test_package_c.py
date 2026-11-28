"""Regressions for the Package C release blockers. Synthetic data only; no database, network or detector model needed."""
import json
import subprocess
import types

import deletions
import package_c
import pytest
import screen


def route_double(spans):
    quiet = types.SimpleNamespace(search=lambda _t: None)
    return types.SimpleNamespace(person_spans=lambda text: spans(text), sensitive=lambda *_a: {}, _CONDUCT=quiet, _CHILD_OR_VICTIM=quiet,
                                 _HEALTH=quiet, _INDIVIDUAL=quiet, _PERSON_WORD=quiet)


def no_second_finder(monkeypatch, caps=()):
    def run(_args, **kw):
        texts = json.loads(kw["input"])
        return subprocess.CompletedProcess([], 0, json.dumps({"person": [[] for _ in texts], "caps": [list(map(list, caps)) for _ in texts]}), "")

    monkeypatch.setattr(screen.subprocess, "run", run)


def event(title, summary="", **kw):
    return {"event_id": "e1", "source_id": screen.COHORT[0], "raw_title": title, "raw_summary": summary, "canonical_url": "https://www.apra.gov.au/x", **kw}


# 1 privacy: a positive person detection is never discarded because its words are ordinary
def test_detected_person_with_ordinary_words_stays_flagged(monkeypatch):
    title = "A note about Will Brown and the standard"
    at = title.index("Will Brown")
    route = route_double(lambda text: [(text.index("Will Brown"), text.index("Will Brown") + 10)] if "Will Brown" in text else [])
    no_second_finder(monkeypatch)
    detector = screen.union_detector(route)
    assert detector(title + ".") == [(at, at + 10)]
    disposition, rules = screen.classify(event(title), "APRA", route, detector)
    assert disposition != "eligible" and any("person_role_unclear" in r for r in rules)


def test_a_capitalised_run_guess_is_not_discarded_either(monkeypatch):
    title = "A note about Chase Fall and the standard"
    at = title.index("Chase Fall")
    route = route_double(lambda _t: [])
    no_second_finder(monkeypatch, caps=[(at, at + 10)])
    detector = screen.union_detector(route)
    assert detector(title + ".") == [(at, at + 10)]
    assert screen.classify(event(title), "APRA", route, detector)[0] != "eligible"


# 2 import: no screening decision means no import, and only the approved cohort
def make(tmp_path, name="exp", synthetic=True):
    package_c.synthetic(str(tmp_path / name))
    if not synthetic:
        manifest = json.loads((tmp_path / name / "manifest.json").read_text())
        manifest["synthetic"] = False
        (tmp_path / name / "manifest.json").write_text(json.dumps(manifest))
    return str(tmp_path / name)


def screening_for(folder, drop=0, **override):
    manifest, data = package_c.load_export(folder)
    records = {e["event_id"]: {"disposition": "eligible", "rules": []} for e in data["events"][drop:]}
    path = folder + f"-screen-{drop}-{len(override)}.json"
    body = {"export_digests": manifest["digests"], "rules_version": package_c.RULES_VERSION, "records": records, **override}
    with open(path, "w") as fh:
        json.dump(body, fh)
    return path, manifest, data


@pytest.mark.parametrize("drop,override", [(146, {}), (1, {}), (0, {"export_digests": {"events": "0"}}), (0, {"rules_version": "older"})])
def test_missing_or_stale_screening_is_refused(tmp_path, drop, override):
    folder = make(tmp_path)
    path, manifest, data = screening_for(folder, drop, **override)
    with pytest.raises(SystemExit):
        package_c.load_screening(path, manifest, data)


def test_an_empty_map_is_not_a_screening(tmp_path):
    folder = make(tmp_path)
    manifest, data = package_c.load_export(folder)
    (tmp_path / "empty.json").write_text("{}")
    with pytest.raises(SystemExit):
        package_c.load_screening(str(tmp_path / "empty.json"), manifest, data)


def test_a_real_export_outside_the_approved_cohort_is_refused(tmp_path):
    with pytest.raises(SystemExit, match="cohort"):
        package_c.load_export(make(tmp_path, synthetic=False))


def test_an_export_cannot_call_real_looking_data_synthetic(tmp_path):
    folder = str(tmp_path / "fake")
    sid = package_c.COHORT[0]
    package_c.write_export(folder, [{"event_id": "11111111-1111-4111-8111-111111111111", "source_id": sid, "canonical_url": "https://www.apra.gov.au/x"}], [],
                           [{"source_id": sid, "source_name": "s", "licence_url": "u", "attribution": "a"}], as_of="x", synthetic=True)
    with pytest.raises(SystemExit, match="synthetic"):
        package_c.load_export(folder)


# 3 relationships: loaded, held and external are distinct, and verification does not trust the loader's own classification
def tiny():
    events = [{"event_id": i, "source_id": "s", "signal_status": "DUPLICATE" if i in ("a", "d") else "SCORED"} for i in ("a", "b", "c", "d")]
    edges = [{"cohort_event_id": "a", "relation": "canonical_of_this", "linked_id": "b"}, {"cohort_event_id": "b", "relation": "corroborates", "linked_id": "c"},
             {"cohort_event_id": "b", "relation": "corroborates", "linked_id": "z"}, {"cohort_event_id": "c", "relation": "has_this_as_canonical", "linked_id": "a"}]
    return {"events": events, "edges": edges, "sources": []}, {"c": {"disposition": "held", "rules": ["x"]}}


def test_endpoint_states_separate_loaded_held_and_external():
    data, holds = tiny()
    rows, edges = package_c.expected(data, holds)
    got = {(e["cohort_event_id"], e["linked_id"]): e["endpoint"] for e in edges}
    assert got == {("a", "b"): "loaded", ("b", "c"): "held", ("b", "z"): "external", ("c", "a"): "loaded"}
    assert {r["event_id"]: r["canonical_state"] for r in rows} == {"a": "loaded", "b": "not_recorded", "d": "not_recorded"}


@pytest.mark.parametrize("target,wrong", [(("a", "b"), "held"), (("b", "c"), "external"), (("b", "z"), "held")])
def test_independent_check_rejects_a_wrong_endpoint(target, wrong):
    data, holds = tiny()
    rows, edges = package_c.expected(data, holds)
    assert package_c.check_states(data, holds, rows, edges) == []
    for e in edges:
        if (e["cohort_event_id"], e["linked_id"]) == target:
            e["endpoint"] = wrong
    assert "endpoint_states" in package_c.check_states(data, holds, rows, edges)


def test_independent_check_rejects_a_wrong_canonical_pointer_and_counts_the_missing_ones():
    data, holds = tiny()
    rows, edges = package_c.expected(data, holds)
    next(r for r in rows if r["event_id"] == "a")["canonical_signal_id"] = None
    next(r for r in rows if r["event_id"] == "a")["canonical_state"] = "not_recorded"
    assert {"canonical_pointers", "duplicates_without_canonical"} <= set(package_c.check_states(data, holds, rows, edges))


# 4 deletion ledger: its absence or damage stops a restore
def chain(n):
    rows = [deletions.genesis()]
    for i in range(n):
        rows.append(deletions.entry(rows[-1], f"00000000-0000-4000-8000-00000000000{i}", "synthetic", True))
    return rows


def test_a_valid_ledger_passes_and_damage_fails():
    rows = chain(3)
    deletions.verify_chain(rows, at_least=3)
    for bad, at_least in (([], 0), (rows[1:], 0), (rows[:2], 3), ([rows[0], rows[2], rows[3]], 0), ([*rows[:2], {**rows[2], "id": "x"}, rows[3]], 0)):
        with pytest.raises(deletions.LedgerError):
            deletions.verify_chain(bad, at_least=at_least)


def test_no_off_host_ledger_is_an_error(monkeypatch, tmp_path):
    fake = types.ModuleType("backup")
    fake.restic = lambda *a, **k: "[]"
    monkeypatch.setitem(__import__("sys").modules, "backup", fake)
    with pytest.raises(deletions.LedgerError):
        deletions.fetch_latest(str(tmp_path / "w"), at_least=0)


def test_retained_metadata_is_searched_for_prohibited_identifiers():
    sql = deletions.scan_sql([("intel", "c_batch"), ("intel", "c_edge")])
    assert "c_batch" in sql and "c_edge" in sql and "::text" in sql


# 5 licence and attribution: fixed per source, checked by the importer itself whatever the export says
RBA_ID = "2c99282c-0f57-4384-950d-f9a71a916f0a"
RBA = ("https://www.rba.gov.au/copyright/", "Source: Reserve Bank of Australia")
APRA = ("https://www.apra.gov.au/copyright", "© Australian Prudential Regulation Authority")
APPROVED = {sid: RBA if sid == RBA_ID else APRA for sid in package_c.COHORT}


def real_shaped(tmp_path, change=None, drop=None, extra=(), synthetic=False):
    """Fictional content under the cohort's source ids: what a real export looks like to the importer."""
    sources = [{"source_id": sid, "source_name": "s", "licence_url": APPROVED[sid][0], "attribution": APPROVED[sid][1]} for sid in package_c.COHORT]
    for row in sources:
        row.update((change or {}).get(row["source_id"], {}))
    events = [{"event_id": f"00000000-0000-4000-9000-00000000000{i}", "source_id": sid, "canonical_url": "https://www.apra.gov.au/x",
               "collected_at": "2026-11-01T00:00:00+00:00"} for i, sid in enumerate(package_c.COHORT)]
    folder = tmp_path / "real"
    package_c.write_export(str(folder), events, [], [*sources, *extra], as_of="x", synthetic=synthetic)
    if drop:
        rows = package_c.read_jsonl(str(folder / "sources.jsonl"))
        for row in rows:
            if row["source_id"] == drop[0]:
                del row[drop[1]]
        (folder / "sources.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    return str(folder)


def test_the_approved_values_are_accepted(tmp_path):
    assert package_c.load_export(real_shaped(tmp_path))[0]["synthetic"] is False


@pytest.mark.parametrize("sid", package_c.COHORT)
@pytest.mark.parametrize("field", ["licence_url", "attribution"])
@pytest.mark.parametrize("kind", ["empty", "null", "altered", "padded", "other_publisher"])
def test_a_wrong_licence_or_attribution_is_refused(tmp_path, sid, field, kind):
    index = ("licence_url", "attribution").index(field)
    good = APPROVED[sid][index]
    other = (APRA if APPROVED[sid] == RBA else RBA)[index]
    value = {"empty": "", "null": None, "altered": good[:-1], "padded": good + " ", "other_publisher": other}[kind]
    with pytest.raises(SystemExit, match="licence or attribution"):
        package_c.load_export(real_shaped(tmp_path, change={sid: {field: value}}))


@pytest.mark.parametrize("field", ["licence_url", "attribution"])
def test_a_missing_licence_or_attribution_is_refused(tmp_path, field):
    with pytest.raises(SystemExit, match="licence or attribution"):
        package_c.load_export(real_shaped(tmp_path, drop=(RBA_ID, field)))


def test_a_swapped_pair_is_refused(tmp_path):
    with pytest.raises(SystemExit, match="licence or attribution"):
        package_c.load_export(real_shaped(tmp_path, change={RBA_ID: {"licence_url": APRA[0], "attribution": APRA[1]}}))


def test_a_second_row_for_a_source_is_refused(tmp_path):
    extra = [{"source_id": RBA_ID, "source_name": "s", "licence_url": "u", "attribution": "a"}]
    with pytest.raises(SystemExit, match="licence or attribution"):
        package_c.load_export(real_shaped(tmp_path, extra=extra))


def test_a_synthetic_export_needs_an_approved_pair_too(tmp_path):
    folder = str(tmp_path / "syn")
    package_c.write_export(folder, [], [], [{"source_id": "made-up", "source_name": "s", "licence_url": "u", "attribution": "a"}], as_of="x", synthetic=True)
    with pytest.raises(SystemExit, match="licence or attribution"):
        package_c.load_export(folder)


# a manifest must say true or false: anything else must not slip past the execution-authority requirement
@pytest.mark.parametrize("value", ["no", "false", 1, None])
def test_synthetic_must_be_a_boolean(tmp_path, value):
    with pytest.raises(SystemExit, match="true or false"):
        package_c.load_export(real_shaped(tmp_path, synthetic=value))


# 6 synthetic means the reserved host itself, not the text ".invalid" somewhere in the address
@pytest.mark.parametrize("url", [
    "https://apra.gov.au/synthetic?tag=example.invalid", "https://apra.gov.au/example.invalid", "https://apra.gov.au/#example.invalid",
    "https://example.invalid@apra.gov.au/x", "https://user:pw@example.invalid/x", "https://example.invalid.apra.gov.au/x",
    "https://notexample.invalid/x", "https://other.invalid/x", "https://example.invalid:8443/x", "https://apra.gov.au\\@example.invalid/x",
    " https://example.invalid/x", "example.invalid/x", "http://example.invalid/x", None])
def test_a_synthetic_address_must_be_the_reserved_host(tmp_path, url):
    folder = str(tmp_path / "syn")
    sources = [{"source_id": "made-up", "source_name": "s", "licence_url": APRA[0], "attribution": APRA[1]}]
    package_c.write_export(folder, [{"event_id": "e", "source_id": "made-up", "canonical_url": url}], [], sources, as_of="x", synthetic=True)
    with pytest.raises(SystemExit, match="synthetic"):
        package_c.load_export(folder)


# 7 contact, lone-name and adverse forms that passed an independent challenge (all fictional)
def verdict(monkeypatch, summary):
    route = route_double(lambda _t: [])
    no_second_finder(monkeypatch)
    return screen.classify(event("A note about the standard", summary), "APRA", route, screen.union_detector(route))


@pytest.mark.parametrize("text", [
    "For questions use +1 (415) 555-0148", "Ring 415-555-0148 today", "Overseas callers use +44 20 7946 0958", "Phone 13 11 14 for help",
    "Contact exampleperson [at] example [dot] invalid", "Write to exampleperson(at)example.invalid", "Write to exampleperson at example dot invalid",
    "Write to exampleperson @ example . invalid"])
def test_other_contact_forms_are_held(monkeypatch, text):
    disposition, rules = verdict(monkeypatch, text)
    assert disposition == "held" and "E-5:direct_contact" in rules


# dial-out prefixes, other separators, and any other long number nobody has classified (all fictional or reserved ranges)
@pytest.mark.parametrize("text", [
    "Questions: 0044 20 7946 0958", "Questions: 00 44 20 7946 0958", "Questions: 0011 44 20 7946 0958", "Questions: 011-44-20-7946-0958",
    "Questions: 00-1-415-555-0148", "Questions: 00.33.1.99.00.12.34", "Questions: (00) 44 20 7946 0958", "Questions: 0044(0)20 7946 0958",
    "Questions: 00442079460958", "Questions: 0044\u00a020\u00a07946\u00a00958", "Questions: 0044\u201120\u20117946\u20110958",
    "Questions: \uff10\uff10\uff14\uff14 20 7946 0958", "Questions: 00\u200b44 20 7946 0958", "Questions: 0412.345.678", "Questions: 0412\u2013345\u2013678"])
def test_dial_out_and_disguised_separator_numbers_are_held(monkeypatch, text):
    disposition, rules = verdict(monkeypatch, text)
    assert disposition == "held" and "E-5:direct_contact" in rules


@pytest.mark.parametrize("text", [
    "Questions: 01632 960983", "Questions: 020/7946/0958", "Questions: 44 20 7946 0958", "Questions: 99 00000 00000", "Quote reference 12 345 678 901",
    "Questions: 0044 - 20 - 7946 - 0958", "Questions: 0044_20_7946_0958", "Questions: 0044\u00b720\u00b77946\u00b70958", "Questions: 44 | 20 | 7946 | 0958"])
def test_an_unclassified_long_number_is_never_eligible(monkeypatch, text):
    disposition, rules = verdict(monkeypatch, text)
    assert disposition != "eligible" and ("E-5:unclassified_long_number" in rules or "E-5:direct_contact" in rules)


@pytest.mark.parametrize("text", [
    "The rule applies from 2026-11-29", "Comments close 29/11/2026", "Data covers 2019-2024 and 2025\u20132026", "Assets were $1,000,000,000 at June 2026",
    "See CPS 230 and CPS 234 from 1 July 2025", "Between 29.11.2026 and 30.11.2026"])
def test_dates_and_amounts_are_not_mistaken_for_numbers_to_call(monkeypatch, text):
    assert verdict(monkeypatch, text) == ("eligible", [])


@pytest.mark.parametrize("text", [
    "Zevra provided the example", "Zevra has said the rule is unclear", "The example was provided by Zevra", "The example came from Zevra",
    "According to Zevra the rule is unclear", "Please ask Zevra about it", "The point was explained, said Zevra"])
def test_a_lone_name_with_an_attribution_cue_is_not_eligible(monkeypatch, text):
    disposition, rules = verdict(monkeypatch, text)
    assert disposition != "eligible" and "E-5:possible_single_name" in rules


@pytest.mark.parametrize("text", [
    "The standard applies from January 2027 to insurers", "The Bank said the rule is unchanged", "APRA noted the CPS 230 timetable",
    "Total assets were $1,000,000 over 2019-2024", "Data to 2026-08-10 was provided by APRA", "Losses at banks rose by 3 per cent"])
def test_ordinary_regulatory_wording_still_passes(monkeypatch, text):
    assert verdict(monkeypatch, text) == ("eligible", [])


@pytest.mark.parametrize("text", ["The firm was found liable for insider dealing", "The adviser pleaded guilty", "The officer was convicted and banned"])
def test_adverse_findings_carry_the_adverse_class(monkeypatch, text):
    assert "E-5:adverse_wording_no_person_found" in verdict(monkeypatch, text)[1]
