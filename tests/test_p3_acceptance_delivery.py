"""Integration defects found in delivered briefs (Priority 3 acceptance), each through the composition and send path. Invented
fixtures; database, Telegram and registers replaced."""
import sys
from datetime import timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_p3_acceptance_a as a

from intelligence import brief_compact as bc
from intelligence import brief_editorial as be2
from intelligence import captains_brief as cb
from intelligence import discovery_selection as ds
from intelligence import eod_assessment as ea
from intelligence import p3_delivery as p3

home, on = a.home, a.on                                   # the same isolation and flag fixtures
NOW, report, bullets = a.NOW, a.report, a.bullets
ALL_CLEAR = ("met the reporting threshold", "met the materiality bar")


class Box(a.Outbox):
    """The outbox with a midday record and earlier delivered briefs, as the brief table would hold them."""

    def __init__(self, monkeypatch, events, earlier=()):
        super().__init__(monkeypatch, events)
        self.midday, plain = None, cb._sb_get

        def read(table, query=""):
            if table == "captains_daily_briefs" and "brief_type=eq.midday" in query:
                return [dict(self.midday)] if self.midday else []
            if table == "captains_daily_briefs" and "brief_type=in." in query:
                return [{"brief_text": x} for x in earlier]
            return plain(table, query)

        monkeypatch.setattr(cb, "_sb_get", read)

    def edition(self, brief_type, **kwargs) -> str:
        self.sent.clear()
        self.stored.clear()
        return self.send(brief_type, **kwargs)


def midday_then(monkeypatch, box, hours_ago=1.0):
    monkeypatch.setattr(cb, "_get_new_signals_since", lambda since: [])
    signals = cb.check_midday_signals((NOW - timedelta(hours=6)).isoformat())
    text = box.edition("midday", signals=signals)
    box.midday = {"brief_text": text, "generated_at": (NOW - timedelta(hours=hours_ago)).isoformat()}
    return text


# 1. no all-clear beside an Australian incident

@pytest.mark.parametrize("brief_type", ["morning", "eod"])
@pytest.mark.parametrize("renderer", ["v2", "v1", "full"])
def test_no_all_clear_beside_an_australian_incident(monkeypatch, on, brief_type, renderer):
    if renderer != "v2":
        monkeypatch.delenv(bc.V2_FLAG)
    if renderer == "full":
        monkeypatch.delenv(bc.FLAG)
    text = Box(monkeypatch, [a.OPERATOR]).edition(brief_type)
    assert "AEMO declares" in text, text
    assert not any(x in text for x in ALL_CLEAR), text


@pytest.mark.parametrize("brief_type", ["morning", "eod"])
def test_an_unnamed_australian_incident_also_stops_the_all_clear(monkeypatch, on, brief_type):
    row = report(21, "Cyberattack on Example Hospital disrupts systems and exposes patient data", 3, "Example Cyber Wire",
                 summary="Example Hospital said a cyberattack disrupted systems and exposed patient data.")
    text = Box(monkeypatch, [row]).edition(brief_type)
    assert "Example Hospital" in text and not any(x in text for x in ALL_CLEAR), text


def test_the_all_clear_stands_when_nothing_australian_is_listed(monkeypatch, on):
    text = Box(monkeypatch, [report(20, "Example council opens a new library", 2)]).edition("eod")
    assert "met the reporting threshold" in text and "Australian incident has been reported" not in text


def test_with_the_flag_off_the_edition_is_not_touched(monkeypatch, on):
    monkeypatch.delenv(ea.FIXES_FLAG)
    monkeypatch.setattr(p3, "consistent_edition", lambda *x, **k: pytest.fail("ran with the flag off"))
    monkeypatch.setattr(cb, "_get_todays_midday_record", lambda: pytest.fail("read with the flag off"))
    Box(monkeypatch, [a.OPERATOR]).edition("eod")


# 2. midday items are not given again unless changed

def test_the_evening_does_not_repeat_what_midday_gave(monkeypatch, on):
    box = Box(monkeypatch, [a.OPERATOR, a.FOREIGN])
    assert "AEMO declares" in midday_then(monkeypatch, box)
    text = box.edition("eod")
    assert "AEMO declares" not in text and "French bank Exemple" not in text, text
    assert "unchanged since, not repeated: 2 item(s)" in text, text
    assert not any(x in text for x in ALL_CLEAR), text          # the incident given at midday still stands


def test_a_midday_item_that_changed_is_repeated_and_says_what(monkeypatch, on):
    title = "Telstra outage leaves customers without mobile service in Victoria"
    first = report(30, title, 3, "ABC News")
    second = report(31, title + ", two deaths reported", 0.2, "ABC News")
    events = [first]
    box = Box(monkeypatch, events)
    box.midday = {"brief_text": f"🟡 {title}", "generated_at": (NOW - timedelta(hours=1)).isoformat()}
    quiet = box.edition("eod")
    listed = [x for x in bullets(quiet, "HOW THE POSITION") if "outlook since 07:00" not in x]   # the direction still names it
    assert title not in "\n".join(listed), quiet
    events.append(second)
    found = ea.given_at_midday([a.be_row(x) for x in events], box.midday, NOW)
    assert any(change for _incident, change in found.values()), found
    text = box.edition("eod")
    assert "Changed since midday:" in text, text


def test_official_warnings_and_open_disruptions_are_never_removed():
    head = ("<b>OPERATIONAL DISRUPTIONS AND HAZARDS</b>\n• Emergency Warning: bushfire at Exampleton (VIC).\n"
            "• Invented rail line closed (ongoing; reported)\n\n<b>OVERNIGHT AND TOMORROW</b>\n"
            "• Emergency Warning bushfire warnings at Exampleton (VIC): watch.\n• Restoration: Invented rail line closed")
    given = {"bushfire at exampleton": ("inc-1", ""), "invented rail line closed": ("inc-2", "")}
    text = p3.consistent_edition(head, given=given, earlier=head)
    assert text.count("Exampleton") == 2 and text.count("Invented rail line closed") == 2 and "not repeated" not in text


# 3. publications are not midday signals

def signal(title, source):
    return {"raw_title": title, "risk_rating": "MEDIUM", "intelligence_source_registry": {"source_name": source}}


def test_midday_carries_no_publication_and_keeps_decisions_and_warnings(monkeypatch, on):
    rows = [signal("APRA and ASIC release notes on Example CEO Roundtables", "APRA Media Releases"),
            signal("APRA and ASIC host Example CEO Roundtables", "ASIC News"),
            signal("APRA imposes licence conditions on Example Super after report", "APRA Media Releases"),
            signal("ACSC alert: critical vulnerability report for Example gateway", "ACSC Alerts")]
    monkeypatch.setattr(cb, "_get_new_signals_since", lambda since: [dict(x) for x in rows])
    box = Box(monkeypatch, [])
    text = box.edition("midday", signals=cb.check_midday_signals((NOW - timedelta(hours=6)).isoformat()))
    assert "Roundtables" not in text and "licence conditions" in text and "ACSC alert" in text, text
    monkeypatch.delenv(ea.FIXES_FLAG)
    assert len(cb.check_midday_signals((NOW - timedelta(hours=6)).isoformat())) == 4


# 4. forward watch

CLAIM = "Theft of invented payment card numbers"
CARD = {"rank": 1, "theme": "cards", "until": "9999", "text": "A statement on the reported theft of payment card numbers",
        "meaning": "It would confirm or leave the report unverified"}
OTHER = {"rank": 2, "theme": "settlement", "until": "9999", "text": "A dated settlement contingency plan", "meaning": "It would show progress"}


def watching(monkeypatch, changed):
    monkeypatch.setattr(be2, "research_findings_by_investigation",
                        lambda: {"INV-X": [{"claim": CLAIM, "status": "reported_unverified", "as_of": "", "finding": "x", "limits": ""}]})
    monkeypatch.setattr(be2, "register_changes", lambda: {"__watch__": [CARD, OTHER]})
    monkeypatch.setattr(be2, "finding_changes", lambda *x, **k: changed)


# Revised requirement (Captain, 8 Dec 2026): an active, material, in-date register watch item stays publishable on its own when the finding
# it monitors is unchanged, unverified or not repeated; quiet and full editions alike; monitoring, never an assertion.

def watching_items(monkeypatch, changed, items):
    watching(monkeypatch, changed)
    monkeypatch.setattr(be2, "register_changes", lambda: {"__watch__": be2.active_watch_items(items)})


@pytest.mark.parametrize("brief_type", ["morning", "eod"])
def test_an_active_register_watch_item_is_kept_when_its_finding_is_not_repeated(monkeypatch, on, brief_type):
    monkeypatch.setenv("BRIEF_READER_EDITORIAL_V1", "1")             # the watch-item rule belongs to the reader form
    watching(monkeypatch, {})
    text = Box(monkeypatch, [a.IDEA]).edition(brief_type)
    assert "theft of payment card numbers" in text and "settlement contingency plan" in text, text
    assert "card numbers were stolen" not in text.lower()          # monitoring wording only: nothing asserts the event
    watching(monkeypatch, {("INV-X", CLAIM): "what was found revised"})
    assert "theft of payment card numbers" in Box(monkeypatch, [a.IDEA]).edition(brief_type)


@pytest.mark.parametrize("brief_type", ["morning", "eod"])
def test_expired_resolved_or_asserting_watch_items_are_not_published(monkeypatch, on, brief_type):
    expired = dict(CARD, until="2000-01-01")
    resolved = [CARD, dict(CARD, status="resolved")]
    asserting = [dict(CARD, meaning="Australian card numbers were stolen and are being sold")]
    for items in ([expired, OTHER], [*resolved, OTHER], [*asserting, OTHER]):
        watching_items(monkeypatch, {}, items)
        text = Box(monkeypatch, [a.IDEA]).edition(brief_type)
        assert "card numbers" not in text and "settlement contingency plan" in text, text


def test_a_generated_watch_line_about_an_unrepeated_finding_is_still_suppressed():
    findings = {"INV-X": [{"claim": CLAIM, "status": "reported_unverified"}]}
    generated = "• Further reporting on the theft of invented payment card numbers: would bear on payments."
    assert be2._without_suppressed([generated], findings, {}) == []
    assert be2._without_suppressed([generated], findings, {}, keep={generated}) == [generated]


def test_quiet_and_full_paths_take_the_same_active_items():
    """Both compose paths read the one list register_changes builds with active_watch_items; the quiet path applies no suppression and
    the full path keeps every active item, so the rule is the same on both."""
    import inspect
    src = inspect.getsource(be2._compose)   # compose() wraps it with the reader editorial pass (BRIEF_READER_EDITORIAL_V1)
    assert src.count("watch_items=watch_items") == 3 and src.count("keep={") == 2
    assert "active_watch_items(watch_items)" in inspect.getsource(be2.register_changes)



def test_the_evening_does_not_repeat_standing_watch_items(monkeypatch, on):
    watching(monkeypatch, None)
    morning = Box(monkeypatch, [a.IDEA]).edition("morning")
    assert "settlement contingency plan" in morning
    text = Box(monkeypatch, [a.IDEA], earlier=[morning]).edition("eod")
    assert "settlement contingency plan" not in text and "Watch items already given and unchanged, not repeated" in text, text


# 5. one single-source item, one time

def test_a_watch_item_does_not_return_under_another_publisher(monkeypatch, on):
    earlier = (f"<b>{ds.WATCH_HEADING}</b>\n• Example Hospital probes cyberattack on patient data systems (iTnews). "
               "Single source; not confirmed or corroborated.")
    later = report(40, "Cyberattack on Example Hospital disrupts systems and exposes patient data", 3, "Example Cyber Wire",
                   summary="Example Hospital said a cyberattack disrupted systems and exposed patient data.")
    assert "Example Hospital" in "\n".join(bullets(Box(monkeypatch, [later]).edition("morning"), ds.WATCH_HEADING))
    text = Box(monkeypatch, [later], earlier=[earlier]).edition("morning")
    assert not bullets(text, ds.WATCH_HEADING), text


# 6. a title alone is not worth noting

def test_a_register_title_is_not_worth_noting(monkeypatch, on):
    bare = report(50, "Telecommunications (Invented Equipment) Technical Standard 2026", 3, "Federal Register of Legislation",
                  summary="Register version in force from 2026-11-24.")
    headline_only = report(51, "Recent experiences of invented offensive security tools", 3, "iTnews")
    text = Box(monkeypatch, [bare, headline_only]).edition("eod")
    assert not bullets(text, ds.VALUE_HEADING), text
