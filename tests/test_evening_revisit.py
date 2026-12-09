"""Evening revisit (BRIEF_EVENING_REVISIT_V1 with EDITION_SIGNIFICANCE_V1 and BRIEF_RELATED_HISTORY_V1): the evening covers every domain,
shows what develops the morning with its history, and does not list again what adds nothing. Synthetic fixtures only."""
from datetime import datetime, timezone

import pytest

from intelligence import eod_assessment as ea
from intelligence import related_history as rh
from intelligence.brief import significance_edition as se

DOMAINS = {"sources": {"UK Foreign Office": ["world", "geopolitics and security", "official"],
                       "Example Wire": ["world", "geopolitics and security", "news"]},
           "domains": {"geopolitics and security": "State action abroad changes exposure."}}
MORNING_AT = datetime(2026, 12, 4, 20, 0, tzinfo=timezone.utc)      # 07:00 Melbourne, 5 Dec
EVENING_AT = datetime(2026, 12, 5, 7, 0, tzinfo=timezone.utc)       # 18:00 Melbourne
MORNING_TEXT = ("<b>MORNING BRIEF — Saturday 05 December 2026</b>\n"
                "- [World · geopolitics and security] Foreign Secretary announces sanctions after missile strikes on port city "
                "(UK Foreign Office; official statement) [00000001]")


def _ev(i, title, source, at="2026-12-05T03:00:00+00:00"):
    return {"id": f"{i:08d}-0000-0000-0000-000000000000", "title": title, "summary": "", "source": source, "source_name": source,
            "collected_at": at, "published_at": at, "url": f"https://x/{i}", "geography": "GB"}


@pytest.fixture
def flags(monkeypatch):
    monkeypatch.setattr(se, "load_records", lambda today: [])
    monkeypatch.setattr(se, "load_domains", lambda path=None: DOMAINS)
    for f in (se.FLAG, ea.REVISIT_FLAG, rh.FLAG):
        monkeypatch.setenv(f, "1")
    return monkeypatch


def _assess(events):
    morning = {"brief_text": MORNING_TEXT, "generated_at": MORNING_AT.isoformat()}
    rows = [{"brief_date": "2026-12-05", "brief_type": "morning", "brief_text": MORNING_TEXT}]
    return dict(ea.assess(events, morning, now=EVENING_AT, edition_rows=rows))


EVENTS = [_ev(2, "Foreign Secretary announces sanctions after missile strikes on port city, 40 ships diverted", "Example Wire"),
          _ev(3, "Foreign Secretary announces sanctions after missile strikes on port city", "Example Wire"),
          _ev(4, "Parliament debates new treaty on undersea cable protection", "UK Foreign Office")]


def test_evening_carries_world_developments_only_with_the_flag(flags):
    on = _assess(EVENTS)
    assert se.SIGNIFICANCE_HEADING in on
    flags.delenv(ea.REVISIT_FLAG)
    assert se.SIGNIFICANCE_HEADING not in _assess(EVENTS)


def test_development_of_the_morning_item_is_shown_with_its_history(flags):
    body = "\n".join(_assess(EVENTS)[se.SIGNIFICANCE_HEADING])
    # reports 2 and 3 are one story; report 2 adds facts, so the story develops the morning item and carries its history
    assert body.count("Foreign Secretary announces sanctions") == 1
    assert "Earlier: first reported here this morning" in body and "[00000001]" in body
    assert "[00000004]" in body                        # an unrelated new development is unaffected


def test_a_repeat_of_the_morning_item_is_not_listed_again(flags):
    body = "\n".join(_assess(EVENTS[1:])[se.SIGNIFICANCE_HEADING])
    assert "Foreign Secretary" not in body.split("- Not listed")[0] and "[00000004]" in body


def test_without_history_the_evening_still_revisits_but_adds_no_history_line(flags):
    flags.delenv(rh.FLAG)
    body = "\n".join(_assess(EVENTS)[se.SIGNIFICANCE_HEADING])
    assert "Earlier:" not in body and "[00000003]" in body


def test_compose_gives_the_reader_what_was_learned(flags):
    from intelligence import brief_editorial as be_
    sections = _assess(EVENTS)
    full = "<b>END-OF-DAY ASSESSMENT — Saturday 05 December 2026</b>\n<i>18:00 AEDT</i>\n\n" + "\n".join(
        x for t, b in sections.items() for x in [f"<b>{t}</b>", *b, ""])
    out = be_.compose(full, MORNING_TEXT)
    assert be_.LEARNED_TITLE in out
    learned = out.split(be_.LEARNED_TITLE)[1]
    assert "Earlier: first reported here this morning" in learned
