"""Reader editorial pass: intelligence stays, process wording goes, uncertainty is stated once, full text untouched (synthetic)."""
from intelligence import brief_compact as bc
from intelligence import reader_editorial as r


def _text(*lines: str) -> str:
    return "\n".join(lines)


READER = _text(
    "<b>END-OF-DAY ASSESSMENT — Tuesday 08 December 2026</b>",
    "<i>Covering 07:00 to 18:00 AEDT</i>",
    "",
    "<b>HOW THE POSITION HAS CHANGED SINCE THE MORNING BRIEF</b>",
    "• Operational resilience outlook since 07:00: cannot be assessed: there is no comparable morning record. This applies to the areas collected only.",
    "• New: Port operator suspends container handling at two terminals. Effect: not assessed.",
    "• Not restated: 3 line(s) unchanged since the last edition, 1 further line(s); all in the full text.",
    "",
    "<b>WHAT WE LEARNED SINCE THIS MORNING</b>",
    "• <b>World · energy:</b> Refinery outage cuts regional fuel supply",
    "  Selected for: stated consequence (outage); develops an earlier-reported development (new evidence).",
    "  Earlier: first reported here this morning; today's reporting adds facts not in the earlier reporting [ab12cd34].",
    "• Not listed again: 4 shown in the previous edition.",
    "• Routine, not ranked: 2 regulator actions against an individual (2 Example Regulator).",
    "",
    "<b>OVERNIGHT AND TOMORROW</b>",
    "• Watch: terminal restart; trigger: operator notice.",
    "",
    "<b>INTELLIGENCE LIMITATIONS</b>",
    ("Collection is absent for energy operational data and water and partial for transport, cloud; silence in those areas is not evidence of "
     "stability. Energy news and policy reporting is collected, but it is not authoritative operational data: AEMO notices and grid outage "
     "data are still not collected. Judgements are AI-drafted and checked by a second AI pass; not human verified."),
    "• Labels: [standing judgement], [investigation assessment] and [standing requirement] are the cumulative record written before today.",
)
FULL = "<b>FULL TEXT</b>\n- Selected for: kept here. Effect: not assessed."


def _edited():
    return r.edit(f"{READER}\n{bc.MARKER}\n{FULL}")


def test_process_wording_removed_intelligence_kept():
    out = _edited().split(bc.MARKER)[0]
    for gone in ("Not restated", "Not listed again", "Routine, not ranked", "Selected for:", "Labels:", "areas collected only",
                 "Effect: not assessed", "cannot be assessed"):
        assert gone not in out, gone
    for kept in ("Port operator suspends container handling", "Refinery outage cuts regional fuel supply", "Earlier: first reported here",
                 "Watch: terminal restart"):
        assert kept in out, kept


def test_uncertainty_stated_once_and_gaps_only_where_relied_on():
    out = _edited().split(bc.MARKER)[0]
    limits = out.split("<b>INTELLIGENCE LIMITATIONS</b>")[1]
    assert "consequences of 1 development(s) above are not yet established" in limits
    assert "absent for energy operational data" in limits and "partial for transport" in limits   # energy and port/transport are reported
    assert "water" not in limits and "cloud" not in limits                                         # nothing reported relies on them
    assert "not human verified" in limits                                                         # provenance stays


def test_full_text_below_marker_unchanged():
    assert _edited().split(bc.MARKER)[1] == "\n" + FULL


def test_empty_position_line_kept_when_it_is_all_there_is():
    text = _text("<b>T</b>", "", "<b>HOW THE POSITION HAS CHANGED SINCE THE MORNING BRIEF</b>",
                      "• Operational resilience outlook since 07:00: cannot be assessed: there is no comparable morning record.")
    assert "cannot be assessed" in r.edit(text)


def test_heading_left_empty_is_removed():
    text = _text("<b>T</b>", "", "<b>WHAT WE LEARNED SINCE THIS MORNING</b>", "• Not listed again: 4 shown in the previous edition.",
                      "", "<b>OVERNIGHT AND TOMORROW</b>", "• Watch: x; trigger: y.")
    out = r.edit(text)
    assert "WHAT WE LEARNED" not in out and "OVERNIGHT AND TOMORROW" in out


def test_no_gap_relied_on_gives_one_generic_line():
    text = _text("<b>T</b>", "", "<b>A</b>", "• Something about satellites.", "", "<b>INTELLIGENCE LIMITATIONS</b>",
                      "Collection is absent for water; silence in those areas is not evidence of stability.")
    assert r.edit(text).endswith(r.GENERIC)


def test_flag_default_off():
    assert not r.enabled({}) and r.enabled({r.FLAG: "1"})


def test_template_variants_are_said_plainly():
    text = _text("<b>T</b>", "", "<b>HOW THE POSITION HAS CHANGED SINCE THE MORNING BRIEF</b>",
                 "• Operational resilience outlook since 07:00: cannot be assessed: no change in severity, duration, exposure or consequence "
                 "is established for Australia. New reporting on one item.",
                 "• No change, not restated: 2 assessments, 1 investigation (cumulative exposure; provider concentration).",
                 "• Change since 07:00 cannot be assessed: too little was collected. Collected sources only; this is not an all-clear.")
    out = r.edit(text)
    assert "No change in severity, duration, exposure or consequence for Australia is established" in out
    assert "Unchanged since the last edition: cumulative exposure; provider concentration." in out
    assert "cannot be assessed" not in out and "not restated" not in out and "Collected sources only" not in out
