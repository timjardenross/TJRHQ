"""Reader editorial pass (flag BRIEF_READER_EDITORIAL_V1, default off): the delivered edition carries intelligence, not process.

Captain feedback on the 8 Dec evening edition: the reader part was dominated by methodology, defensive qualifications, collection
limitations and statements of what was not assessed. This pass applies the editorial principles to the delivered part only:

  * process wording is removed: selection method ("Selected for"), what was counted or not restated, candidate links, the label key;
  * per-item "not assessed" qualifications are consolidated into one statement of uncertainty;
  * a position line that only says nothing can be assessed is dropped when the section says something else;
  * collection gaps are named only where the edition relies on that sector, so a gap that affects interpretation stays visible;
  * a heading left with nothing under it is removed.

It never adds a claim, never removes a development, a warning, a judgement or an indicator, and never touches the full text below
``brief_compact.MARKER``, where collection gaps, selection reasons and counts stay for operational assurance. Deterministic, pure.
"""
from __future__ import annotations

import os
import re

FLAG = "BRIEF_READER_EDITORIAL_V1"

_PROCESS_LINE = re.compile(r"^\s*(?:• )?(?:Not restated|Not listed|Routine, not ranked|Not shown|Selected for:|Candidate link|"
                           r"Labels: \[standing judgement\]|Watch items already|Developments already)")
_PROCESS_SENTENCE = (
    re.compile(r"\s*Beyond the standing assessments, this edition lists [^.]*?against the standing record\."),
    re.compile(r"\s*\d+ further development\(s\) are already evidence in the standing assessments above\."),
    re.compile(r"\s*This applies to the areas collected only\."),
    re.compile(r"\s*Collected sources only; this is not an all-clear\."),
)
_NOT_ASSESSED = re.compile(r"\s*(?:Effect|Consequence): (?:not assessed|cannot be assessed from the (?:reporting held|headline))\.")
_EMPTY_POSITION = re.compile(r"cannot be assessed|nothing was collected")
# our own template wording, said plainly: a finding of no change is a finding, and what is unchanged is named without counts
_REWRITE = (
    (re.compile(r"(?:Operational resilience outlook since 07:00|Direction): cannot be assessed: no change in ([^.]*?) is established for "
                r"Australia\.?"), r"No change in \1 for Australia is established since the last edition."),
    (re.compile(r"No change, not restated: [^(]*\((.*)\)\."), r"Unchanged since the last edition: \1."),
    (re.compile(r"Unchanged since the last brief, not restated: (.*?)\. Wording and limits are in the portal\."), r"Unchanged since the last brief: \1."),
    (re.compile(r"\s*Collected sources only[^.]*\."), ""),
)
_PROCESS_ONLY = re.compile(r"^\s*Why it matters: cannot be assessed from the record\.$")
_HEADING = re.compile(r"^<b>[^<]+</b>$")
_LIMITS = "INTELLIGENCE LIMITATIONS"
_GAP = re.compile(r"Collection is (?:absent for (?P<none>.+?))?(?: and )?(?:partial for (?P<part>.+?))?; silence in those areas is not "
                  r"evidence of stability\.")
_ENERGY = re.compile(r"Energy news and policy reporting is collected[^.]*\.[^.]*\.")
GENERIC = "Silence in areas not collected is not evidence of stability."


def enabled(env: dict | None = None) -> bool:
    return (env if env is not None else os.environ).get(FLAG, "").strip().lower() in ("1", "true", "yes", "on")


def _names(group: str | None) -> list[str]:
    return [x.strip() for x in re.split(r",| and ", group or "") if x.strip()]


def _relied_on(gap_name: str, low: str) -> bool:
    """True when the edition's own content mentions the sector a collection gap concerns (its name or the edition's sector words)."""
    from intelligence.brief_editorial import _SECTORS
    name, first = gap_name.lower(), gap_name.split()[0].lower()
    words = {name, first, *dict(_SECTORS).get(name, dict(_SECTORS).get(first, ()))}
    return any(re.search(rf"\b{re.escape(w)}", low) for w in words)


def _relevant_limits(paragraph: str, body: str) -> str:
    """The limitations paragraph with collection gaps kept only for sectors the edition's own content mentions."""
    low = body.lower()

    def gap(m: re.Match) -> str:
        none = [x for x in _names(m.group("none")) if _relied_on(x, low)]
        part = [x for x in _names(m.group("part")) if _relied_on(x, low)]
        if not none and not part:
            return ""
        said = ([f"absent for {' and '.join(none)}"] if none else []) + ([f"partial for {', '.join(part)}"] if part else [])
        return f"Collection is {' and '.join(said)}; silence in those areas is not evidence of stability."

    text = _GAP.sub(gap, paragraph)
    if "energy" not in low:
        text = _ENERGY.sub("", text)
    return " ".join(text.split())


def edit(text: str) -> str:
    """The reader part edited; anything from the full-detail marker on is returned unchanged."""
    from intelligence import brief_compact as bc
    head, sep, tail = text.partition(f"\n{bc.MARKER}")
    lines = head.split("\n")
    out: list[str] = []
    not_assessed = 0
    section = ""
    for line in lines:
        if _HEADING.match(line.strip()):
            section = line
            out.append(line)
            continue
        if _PROCESS_LINE.match(line) or _PROCESS_ONLY.match(line):
            continue
        for rx, new in _REWRITE:
            line = rx.sub(new, line)
        for rx in _PROCESS_SENTENCE:
            line = rx.sub("", line)
        line, n = _NOT_ASSESSED.subn("", line)
        not_assessed += n
        if not line.strip():
            out.append("")
            continue
        if line.strip() == "•":
            continue
        if "HOW THE POSITION HAS CHANGED" in section and _EMPTY_POSITION.search(line):
            line = "\x00" + line                             # dropped below if the section says anything else
        out.append(line)
    out = _settle_positions(out)
    body, inside = [], False
    for x in out:
        if _HEADING.match(x.strip()):
            inside = _LIMITS in x
        elif not inside:
            body.append(x)
    body = "\n".join(body)
    edited, in_limits = [], False
    for line in out:
        if _HEADING.match(line.strip()):
            in_limits = _LIMITS in line
            edited.append(line)
            continue
        if in_limits and line.strip():
            kept = _relevant_limits(line.removeprefix("• "), body)
            if not_assessed:
                kept = f"The consequences of {not_assessed} development(s) above are not yet established from the reporting. {kept}".strip()
            line = f"{'• ' if line.startswith('• ') else ''}{kept or GENERIC}"
            not_assessed = 0
        edited.append(line)
    result = re.sub(r"\n{3,}", "\n\n", "\n".join(_without_empty_headings(edited))).strip()
    return f"{result}\n{sep}{tail}" if sep else result


def _settle_positions(lines: list[str]) -> list[str]:
    """A position line marked as saying only 'cannot be assessed' is kept (unmarked) when it is the section's only line."""
    out, n = [], 0
    while n < len(lines):
        if _HEADING.match(lines[n].strip()):
            end = next((k for k in range(n + 1, len(lines)) if _HEADING.match(lines[k].strip())), len(lines))
            block = lines[n + 1:end]
            others = [x for x in block if x.strip() and not x.startswith("\x00")]
            out += [lines[n], *[x.removeprefix("\x00") for x in block if not x.startswith("\x00") or not others]]
            n = end
        else:
            out.append(lines[n].removeprefix("\x00"))
            n += 1
    return out


def _without_empty_headings(lines: list[str]) -> list[str]:
    out = []
    for n, line in enumerate(lines):
        if _HEADING.match(line.strip()) and n:
            following = next((x for x in lines[n + 1:] if x.strip()), "")
            if not following or _HEADING.match(following.strip()):
                continue
        out.append(line)
    return out


__all__ = ["FLAG", "GENERIC", "edit", "enabled"]
