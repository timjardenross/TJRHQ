"""Read-only replay of the morning, midday and evening selections with the Priority 3 flags off and on.

It never writes to a database, sends nothing and calls no provider. Input is a snapshot taken through a read-only query command
(``--fetch``) and, optionally, copies of the judgement and investigation registers. Snapshots hold publishers' text: keep them out of
the repository.

    python tools/intelligence/replay_briefs.py --data DIR --fetch --query-cmd CMD --since 2026-11-23
    python tools/intelligence/replay_briefs.py --data DIR --dates 2026-11-27,2026-11-28 [--env flags.json] [--registers DIR] [--show]
    python tools/intelligence/replay_briefs.py --data DIR --held DIR [--registers DIR] --out DIR      # recompose stored editions

``--held`` recomposes the full detail kept below the marker of ``morning-stored.txt`` and ``eod-stored.txt``, so official warnings and
standing products are the ones the edition really had. Metrics of every delivered text are written to ``--out`` as metrics.json.

``CMD`` takes one SELECT as its argument and prints one JSON object per row. ``--env`` is a JSON object of the production flags to
replay under. Limits: official warnings, the standing products and capacity are not replayed; the morning record the evening is
compared with is the replayed one unless ``--morning DATE=FILE`` gives the stored text; rank and suppression values are today's.
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from urllib.parse import unquote
from zoneinfo import ZoneInfo

LOCAL = ZoneInfo("Australia/Melbourne")
P3_FLAGS = {"PDB_P3_BRIEF_FIXES": "1", "PDB_P3_CONSEQUENCE_SELECTION": "1", "PDB_P3_MIDDAY_BASELINE": "1"}
# structural caps on what the flags can add to one brief: the change block (4 lines and an overflow line) and the selected items (2)
CAPS = {"change": 5, "selected": 2}
EVENT_COLUMNS = ("e.event_id,e.source_id,e.raw_title,e.raw_summary,e.geography,e.collected_at,e.published_at,e.canonical_url,e.suppressed,"
                 "e.signal_status,e.rank_score,e.publisher_domain,e.publisher_family,e.published_at_basis,e.published_at_precision,"
                 "e.published_at_confidence,e.event_window_start,e.event_window_end,s.source_name,s.url as source_url,s.rss_url")


def fetch(data: str, query_cmd: str, since: str) -> None:
    def run(sql: str) -> list[dict]:
        out = subprocess.run([query_cmd, sql], capture_output=True, text=True, check=True).stdout
        return [json.loads(x) for x in out.split("\n") if x.strip()]

    since = date.fromisoformat(since).isoformat()
    os.makedirs(data, exist_ok=True)
    cursor, count = None, 0
    with open(os.path.join(data, "events.jsonl"), "w", encoding="utf-8") as fh:
        while True:                                                   # small keyset pages
            where = f"e.collected_at>='{since}T00:00Z'"
            if cursor:
                where += f" and (e.collected_at,e.event_id)>('{cursor[0]}'::timestamptz,'{cursor[1]}'::uuid)"
            # the date is parsed above, the cursor comes from the rows just read, and CMD is a read-only role
            rows = run(f"select {EVENT_COLUMNS} from assurance.events e join assurance.sources s using(source_id) where {where} "  # nosec B608
                       "order by e.collected_at,e.event_id limit 700")
            if not rows:
                break
            fh.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
            count, cursor = count + len(rows), (rows[-1]["collected_at"], rows[-1]["event_id"])
    with open(os.path.join(data, "sources.jsonl"), "w", encoding="utf-8") as fh:
        fh.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in run("select source_id,source_name,url,rss_url from assurance.sources"))
    print(f"fetched {count} events")


def _ts(value: str) -> datetime:
    return datetime.fromisoformat(value.replace(" ", "T").replace("Z", "+00:00"))


def _lines(path: str) -> list[dict]:
    with open(path, encoding="utf-8") as fh:
        return [json.loads(x) for x in fh if x.strip()]


class Snapshot:
    def __init__(self, data: str):
        from intelligence.collection_permissions import excluded_publisher

        self.rows = [r for r in _lines(os.path.join(data, "events.jsonl"))
                     if not excluded_publisher(r.get("source_name"), r.get("source_id"), r.get("canonical_url"))]
        for r in self.rows:
            r["_at"] = _ts(r["collected_at"])
            r["intelligence_source_registry"] = {"source_name": r["source_name"], "url": r["source_url"], "rss_url": r["rss_url"]}
        self.sources = _lines(os.path.join(data, "sources.jsonl"))

    def getter(self, asof: datetime):
        """The three event queries the selections make, answered as of ``asof``."""
        def get(table: str, query: str) -> list[dict]:
            if table != "intelligence_events":
                return []
            if "canonical_url=in." in query:
                operand = unquote(re.search(r"canonical_url=in\.([^&]*)", query).group(1))
                urls = {json.loads(x) for x in re.findall(r'"(?:\\.|[^"\\])*"', operand)}
                before = _ts(unquote(re.search(r"collected_at=lt\.([^&]*)", query).group(1)))
                return [dict(r) for r in self.rows if r["canonical_url"] in urls and r["_at"] < before]
            if "collected_at=lte." in query:
                return []                                             # everything was returned in the first page
            since = _ts(unquote(re.search(r"collected_at=gte\.([^&]*)", query).group(1)))
            found = [r for r in self.rows if since <= r["_at"] <= asof and r["signal_status"] != "DUPLICATE"]
            # the midday query filters and orders by rank; the evidence read may also SELECT rank_score (EDITION_CONSOLIDATION_V1)
            if "order=rank_score" in query or "rank_score=gte" in query or "suppressed=eq.false" in query:
                floor = re.search(r"rank_score=gte\.(\d+)", query)
                found = [r for r in found if not r["suppressed"] and float(r["rank_score"] or 0) >= float(floor.group(1) if floor else 0)
                         and not r["raw_title"].startswith(("CVE-", "GitHub Status:")) and "CVSSv3" not in (r["raw_summary"] or "")]
                return [dict(r) for r in sorted(found, key=lambda r: -float(r["rank_score"] or 0))[:30]]
            return [dict(r) for r in sorted(found, key=lambda r: r["_at"], reverse=True)]
        return get


def _registers(source: str | None, into: str, asof: datetime) -> None:
    """Copies of the registers holding only what had been recorded by ``asof``."""
    for name in ("judgements", "investigations"):
        os.makedirs(os.path.join(into, name), exist_ok=True)
        folder = os.path.join(source or "", name)
        for file in sorted(os.listdir(folder)) if source and os.path.isdir(folder) else []:
            path, copy = os.path.join(folder, file), os.path.join(into, name, file)
            if file == "register.jsonl":                              # judgements and findings: held back to their record time
                with open(copy, "w", encoding="utf-8") as fh:
                    from intelligence.p3_delivery import permitted_rows
                    fh.writelines(json.dumps(r, ensure_ascii=False) + "\n"
                                  for r in permitted_rows([r for r in _lines(path) if not r.get("at") or _ts(r["at"]) <= asof]))
            elif file == "investigations.jsonl":                      # the case register: the prefix recorded by ``asof``, with its mark
                _case_register(folder, os.path.join(into, name), asof)
            elif file in ("investigations.mark", "detail.txt"):        # written with the case register / a later output: never copied
                continue
            elif os.path.isfile(path):
                shutil.copyfile(path, copy)


def _case_register(folder: str, into: str, asof: datetime) -> None:
    """The append-only case register as it stood at ``asof``: the longest prefix of lines whose records were written by then (an
    unreadable or undated line ends the prefix), and a mark acknowledging exactly those lines."""
    kept: list[str] = []
    with open(os.path.join(folder, "investigations.jsonl"), encoding="utf-8") as fh:
        for line in fh:
            try:
                at = json.loads(line).get("at")
            except ValueError:
                break
            if not at or _ts(at) > asof:
                break
            kept.append(line)
    with open(os.path.join(into, "investigations.jsonl"), "w", encoding="utf-8") as fh:
        fh.writelines(kept)
    with open(os.path.join(into, "investigations.mark"), "w", encoding="ascii") as fh:
        fh.write(json.dumps({"lines": len(kept), "interrupted": []}))


def _clock(module, moment: datetime):
    class At(datetime):
        @classmethod
        def now(cls, tz=None):
            return moment.astimezone(tz) if tz else moment.astimezone(timezone.utc).replace(tzinfo=None)
    module.datetime = At


class Replay:
    def __init__(self, snapshot: Snapshot, registers: str | None, morning_files: dict[str, str]):
        from intelligence import (
            brief_compact,
            brief_evidence,
            captains_brief,
            collection_permissions,
            eod_assessment,
            investigation_brief,
            judgement_brief,
        )
        self.bc, self.cb, self.ea, self.ib, self.jb, self.be = (brief_compact, captains_brief, eod_assessment, investigation_brief,
                                                               judgement_brief, brief_evidence)
        collection_permissions._registry = lambda: [SimpleNamespace(api_endpoint=None, **r) for r in snapshot.sources]
        problems = collection_permissions.unmatched()                 # worked out once: it is slow and does not change in a run
        if problems:
            raise SystemExit(f"collection permissions cannot be trusted: {problems[:3]}")
        collection_permissions.unmatched = lambda: problems
        self.snapshot, self.registers, self.morning_files = snapshot, registers, morning_files
        self.morning_times: dict[str, str] = {}

    def _wrap(self, heading: str, clock: str, sections, extra: list[str]) -> str:
        lines = [f"<b>{heading}</b>", f"<i>{clock} AEDT</i>", ""]
        for title, body in sections:
            lines += [f"<b>{html.escape(title)}</b>", *[html.escape(x, quote=False) for x in body], ""]
        notice = os.environ.get("BRIEF_COLLECTION_NOTICE", "").strip()
        return (self.cb._notice_block(notice) if notice else "") + "\n".join(lines + extra)

    def _analyst(self, day: date, asof: datetime, work: str) -> tuple[list[str], list[str]]:
        _registers(self.registers, work, asof)
        os.environ["INTEL_INVESTIGATIONS_DIR"] = os.path.join(work, "investigations")
        from intelligence import judgements as jd
        os.environ[jd.DIR_ENV] = os.path.join(work, "judgements")
        judged = self.jb.morning_section(day) if self.registers else None
        invs = []
        if self.registers:
            body = self.ib.morning_section(day, lambda *_a: [])
            invs = [] if body is None else [f"<b>{html.escape(self.ib.HEADING)}</b>", *[html.escape(x, quote=False) for x in body], ""]
        head = [] if judged is None else [f"<b>{self.cb._EOD_JUDGEMENTS_HEADING}</b>", *[html.escape(x, quote=False) for x in judged], ""]
        return head, invs

    def _finish(self, kind: str, text: str, moment: datetime, state: dict) -> str:
        """The two passes ``send_brief`` makes last, over the replayed reads."""
        self.cb._sb_request = self.snapshot.getter(moment)
        self.cb._get_todays_midday_record = lambda: state.get("midday")
        self.cb._recent_delivered = lambda: "\n".join(reversed(state.get("history", [])[-self.cb.RECENT_BRIEFS:]))
        _clock(self.cb, moment)
        _clock(self.be, moment)
        text = self.cb._finished_edition(kind, self.cb._consistent_edition(kind, text))
        self.cb.datetime = self.be.datetime = datetime
        return text

    def held(self, folder: str, work: str) -> dict:
        """The stored editions, recomposed from their own full detail. The evening is compared with the recomposed morning."""
        out, state = {}, {"history": []}
        previous = None
        for kind, name, hour in (("morning", "morning-stored.txt", 7), ("eod", "eod-stored.txt", 18)):
            with open(os.path.join(folder, name), encoding="utf-8") as fh:
                full = fh.read().split(f"\n{self.bc.MARKER}", 1)[-1].lstrip("\n")
            day = datetime.strptime(re.search(r"(\d{1,2} [A-Z][a-z]+ \d{4})", full).group(1), "%d %B %Y").date()  # noqa: DTZ007 - a date only
            moment = datetime(day.year, day.month, day.day, hour, 5, tzinfo=LOCAL).astimezone(timezone.utc)
            self._analyst(day, moment, work)
            stored = self._finish(kind, self.bc.compose(full, previous), moment, state)
            out[kind] = self.bc.delivered_part(stored)
            state["history"].append(out[kind])
            previous = stored
        return out

    def day(self, day: date, state: dict) -> dict:
        """One day's three selections. ``state`` carries the previous stored briefs from one replayed day to the next."""
        at = lambda h, m: datetime(day.year, day.month, day.day, h, m, tzinfo=LOCAL).astimezone(timezone.utc)
        caveat = os.environ.get("BRIEF_COLLECTION_NOTICE", "").strip().rstrip(".") or None
        out = {}
        with tempfile.TemporaryDirectory() as work:
            hh, mm, *ss = (int(x) for x in self.morning_times.get(day.isoformat(), "07:05").split(":"))
            morning_at = at(hh, mm) + timedelta(seconds=ss[0] if ss else 0)
            events = self.be.load_events(self.snapshot.getter(morning_at), hours=self.ea.WINDOW_HOURS, now=morning_at)
            _head, invs = self._analyst(day, morning_at, work)
            sections = self.ea.assess_morning(events, state.get("morning"), now=morning_at, caveat=caveat, evening_row=state.get("evening"),
                                              edition_rows=state.get("editions"))
            judged = _head[1:-1] if _head else None
            if judged is not None:
                sections[1] = (sections[1][0], [html.unescape(x) for x in judged])
            full = self._wrap(f"MORNING BRIEF — {day.strftime('%A %d %B %Y')}", "07:00", sections, invs)
            stored = self.bc.compose(full, (state.get("evening") or state.get("morning") or {}).get("brief_text"))
            stored = self._finish("morning", stored, morning_at, state)
            out["morning"] = self.bc.delivered_part(stored)
            out["morning_full"] = stored
            state.setdefault("history", []).append(out["morning"])
            state["morning"] = {"brief_text": stored, "generated_at": morning_at.isoformat(), "collection_caveat": caveat}
            if given := self.morning_files.get(day.isoformat()):
                with open(given, encoding="utf-8") as fh:
                    state["morning"]["brief_text"] = fh.read()
            # the stored editions related history reads (captains_daily_briefs rows), in the order they were stored
            state.setdefault("editions", []).append({"brief_date": day.isoformat(), "brief_type": "morning",
                                                     "brief_text": state["morning"]["brief_text"]})

            midday_at = at(12, 30)
            self.cb._sb_request = self.snapshot.getter(midday_at)
            self.cb._get_todays_morning_record = lambda: state["morning"]
            _clock(self.cb, midday_at)
            _clock(self.be, midday_at)
            out["midday"] = self.cb.check_midday_signals(morning_at.isoformat())
            # the scheduler's own fallback after a restart: 06:00 UTC of the current UTC day
            out["midday_after_restart"] = self.cb.check_midday_signals(midday_at.strftime("%Y-%m-%dT06:00:00Z"))
            self.cb.datetime = self.be.datetime = datetime
            state["midday"] = None
            if out["midday"]:
                _clock(self.cb, midday_at)
                state["midday"] = {"brief_text": self.cb.generate_midday_update(out["midday"]), "generated_at": midday_at.isoformat()}
                self.cb.datetime = datetime

            evening_at = at(18, 0)
            events = self.be.load_events(self.snapshot.getter(evening_at), hours=self.ea.WINDOW_HOURS, now=evening_at)
            head, invs = self._analyst(day, evening_at, work)
            sections = self.ea.assess(events, state["morning"], now=evening_at, caveat=caveat, edition_rows=state.get("editions"))
            full = self._wrap(f"END-OF-DAY ASSESSMENT — {day.strftime('%A %d %B %Y')}", "18:00", [], head)
            full += "\n" + "\n".join(x for t, b in sections for x in [f"<b>{html.escape(t)}</b>", *[html.escape(y, quote=False) for y in b], ""])
            full += "\n" + "\n".join(invs)
            stored = self._finish("eod", self.bc.compose(full, state["morning"]["brief_text"]), evening_at, state)
            out["evening"] = self.bc.delivered_part(stored)
            out["evening_full"] = stored
            state["history"].append(out["evening"])
            out["evening_items"] = (len(events), len(self.ea.build_items(events, self.ea.parse_morning(state["morning"]), evening_at)))
            state["evening"] = {"brief_text": stored, "generated_at": evening_at.isoformat(), "collection_caveat": caveat}
            state["editions"].append({"brief_date": day.isoformat(), "brief_type": "eod", "brief_text": stored})
        return out


_NOT_REPEATABLE = re.compile(r"^(?:• )?(?:official warning|warning|emergency warning|watch and act|advice)|^collection is |not an all-clear",
                             re.IGNORECASE)
_PORTAL_RX = re.compile(r"(?:in|see|via) the portal|portal brief|portal has|/intelligence-workbench", re.IGNORECASE)
_INDEPENDENT_RX = re.compile(r"independent(?:ly)?[ -](?:AI|model)|(?:reviewed|checked|verified) by an independent", re.IGNORECASE)
_NOTHING_RX = re.compile(r"met the (?:reporting threshold|materiality bar|change threshold)|current hazards: 0\b", re.IGNORECASE)
_WARNED_RX = re.compile(r"Emergency Warning|Watch and Act|warnings are active", re.IGNORECASE)


def _sentences(text: str) -> list[str]:
    plain = html.unescape(re.sub(r"<[^>]+>", "", text))
    found = (x.strip() for line in plain.split("\n") for x in re.split(r"(?<=[.!?])\s+", line))
    return [" ".join(x.removeprefix("• ").split()).casefold() for x in found if len(x) >= 60 and not _NOT_REPEATABLE.search(x)]


def metrics(text: str, history: list[str]) -> dict:
    """Counts on one delivered text. ``history``: the earlier delivered texts, newest last; repeats are measured against two."""
    from intelligence.brief_editorial import headline_core

    given = {x for earlier in history[-2:] for x in _sentences(earlier)}
    cores = [c for line in text.split("\n") if line.startswith("• ") and not _NOT_REPEATABLE.search(line) and (c := headline_core(line))]
    repeated = [x for x in _sentences(text) if x in given]
    warned = bool(_WARNED_RX.search(text))
    return {"characters": len(text), "bullets": sum(x.startswith("• ") for x in text.split("\n")),
            "sentences_repeated": len(repeated), "characters_repeated": sum(map(len, repeated)),
            "items_twice_in_edition": len(cores) - len(set(cores)),
            "nothing_beside_warning": len(_NOTHING_RX.findall(text)) if warned else 0,
            "deteriorated_on_newness": len(re.findall(r"deteriorated: new monitored", text)),
            "portal_pointers": len(_PORTAL_RX.findall(text)), "independence_claims": len(_INDEPENDENT_RX.findall(text)),
            "coverage_statements": len(re.findall(r"Insufficient coverage|Collection is (?:absent|partial|incomplete)", text)),
            "warning_places_named_twice": _places_twice(text), "quiet": int("a quiet edition" in text)}


def _places_twice(text: str) -> int:
    """Warning places named on more than one line of the edition."""
    lines = html.unescape(text).split("\n")
    places = set()
    for line in lines:
        if found := re.match(r"• (?:Emergency Warning|Watch and Act): [\w ]+? at (.+) \([A-Z]{2,3}\)\.$", line):
            places |= {p.strip() for p in re.split(r", | and \d+ more", found.group(1)) if p.strip()}
    return sum(sum(p in line for line in lines) > 1 for p in places)


def counts(text: str) -> dict:
    """Bullet lines in a delivered brief: all of them, and those in the sections the flags can add to."""
    heading, total, found = "", 0, {"change": 0, "selected": 0}
    for line in text.split("\n"):
        if line.startswith("<b>") and line.endswith("</b>"):
            heading = line
        elif line.startswith("• "):
            total += 1
            if "ALSO REPORTED, WITH A STATED CONSEQUENCE" in heading:
                found["selected"] += 1
            elif "HOW THE POSITION" in heading and re.match(
                    r"• (?:(?:New|Escalating|Deteriorating|Improving|Resolved|Confirmation strengthened)(?:, international)?:|Regulatory decision or|"
                    r"Regulator publication|\d+ further change)", line):
                found["change"] += 1
    return {"bullets": total, **found}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--data", required=True)
    parser.add_argument("--fetch", action="store_true")
    parser.add_argument("--query-cmd")
    parser.add_argument("--since", default="2026-11-23")
    parser.add_argument("--dates", default="")
    parser.add_argument("--env", help="JSON object of production flags")
    parser.add_argument("--registers", help="folder holding judgements/ and investigations/ register copies")
    parser.add_argument("--morning", action="append", default=[], help="DATE=FILE: stored morning text to compare that evening with")
    parser.add_argument("--repo", default=os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    parser.add_argument("--out", help="folder for the delivered texts")
    parser.add_argument("--show", action="store_true")
    parser.add_argument("--morning-times", default="", help="DATE=HH:MM,...: each morning's evidence cutoff (default 07:05), e.g. the "
                                                             "edition's recorded generation time")
    parser.add_argument("--dev-drafts", action="store_true", help="development only: show register judgements that have not had "
                                                                   "evidence review, labelled as development drafts")
    parser.add_argument("--flag", action="append", default=[], help="KEY=VALUE set after the production flags (development flags)")
    parser.add_argument("--held", help="folder holding morning-stored.txt and eod-stored.txt")
    args = parser.parse_args(argv)
    if args.fetch:
        if not args.query_cmd:
            parser.error("--fetch needs --query-cmd")
        fetch(args.data, args.query_cmd, args.since)
        return 0
    sys.path.insert(0, args.repo)
    for key in [k for k in os.environ if k.startswith(("BRIEF_", "PDB_", "SUPABASE_", "TELEGRAM_"))]:
        del os.environ[key]
    if args.env:
        with open(args.env, encoding="utf-8") as fh:
            os.environ.update({k: v for k, v in json.load(fh).items()
                               if k.startswith(("BRIEF_", "DELIVERY_TIERS", "INTEL_PROVENANCE", "INTELLIGENCE_METADATA"))})
    os.environ.update({"BRIEF_COMPACT_V1": "1", "BRIEF_COMPACT_V2": "1"})
    os.environ.update(dict(x.split("=", 1) for x in args.flag))
    if args.dev_drafts:
        os.environ["PDB_DEV_UNREVIEWED_DRAFTS"] = "1"                 # honoured only for registers outside /var/lib/tjrhq
    snapshot = Snapshot(args.data)
    replay = Replay(snapshot, args.registers, dict(x.split("=", 1) for x in args.morning))
    replay.morning_times = dict(x.split("=", 1) for x in args.morning_times.split(",") if x)
    days = [date.fromisoformat(d) for d in args.dates.split(",") if d]
    results, over, measured = {}, [], {}
    for label, flags in (("off", {}), ("on", P3_FLAGS)):
        for key in P3_FLAGS:
            os.environ.pop(key, None)
        os.environ.update(flags)
        state: dict = {}
        if days:
            replay.day(days[0] - timedelta(days=1), state)            # so the first day has a previous brief
        for day in days:
            results[label, day] = replay.day(day, state)
    for label, flags in (("off", {}), ("on", P3_FLAGS)):
        history: list[str] = []
        for day in days:
            for kind in ("morning", "evening"):
                measured.setdefault(f"{day} {kind}", {})[label] = metrics(results[label, day][kind], history)
                history.append(results[label, day][kind])
        if args.held:
            for key in P3_FLAGS:
                os.environ.pop(key, None)
            os.environ.update(flags)
            with tempfile.TemporaryDirectory() as work:
                held = replay.held(args.held, work)
            measured.setdefault("held morning", {})[label] = metrics(held["morning"], [])
            measured.setdefault("held eod", {})[label] = metrics(held["eod"], [held["morning"]])
            if args.out:
                os.makedirs(args.out, exist_ok=True)
                for kind, text in held.items():
                    with open(os.path.join(args.out, f"held-{kind}-{label}.txt"), "w", encoding="utf-8") as fh:
                        fh.write(text + "\n")
    totals = {label: {k: sum(v[label][k] for v in measured.values() if label in v) for k in next(iter(measured.values()))[label]}
              for label in ("off", "on")} if measured else {}
    if args.out and measured:
        os.makedirs(args.out, exist_ok=True)
        with open(os.path.join(args.out, "metrics.json"), "w", encoding="utf-8") as fh:
            json.dump({"editions": measured, "totals": totals}, fh, indent=1)
    for label, total in totals.items():
        print(f"TOTAL {label}: {total}")
    for day in days:
        for label in ("off", "on"):
            r = results[label, day]
            morning, evening = counts(r["morning"]), counts(r["evening"])
            print(f"{day} {label:3} morning {morning} | midday {len(r['midday'])} (after restart {len(r['midday_after_restart'])}) | "
                  f"evening {evening} | reports/incidents {r['evening_items']}")
            for kind, found in (("morning", morning), ("evening", evening)):
                over += [f"{day} {label} {kind} {k}={found[k]}" for k, cap in CAPS.items() if found[k] > cap]
            if args.out:
                os.makedirs(args.out, exist_ok=True)
                for kind in ("morning", "evening"):
                    with open(os.path.join(args.out, f"{day}-{kind}-{label}.txt"), "w", encoding="utf-8") as fh:
                        fh.write(r[kind] + "\n")
                    if r.get(f"{kind}_full"):          # the full stored record (detail below the marker), for comparison
                        with open(os.path.join(args.out, f"{day}-{kind}-{label}-full.txt"), "w", encoding="utf-8") as fh:
                            fh.write(r[f"{kind}_full"] + "\n")
                with open(os.path.join(args.out, f"{day}-midday-{label}.txt"), "w", encoding="utf-8") as fh:
                    fh.writelines(f"{s.get('raw_title')} | {s.get('selection_note', '')}\n" for s in r["midday_after_restart"])
            if args.show:
                print(r["evening"])
    print("CAPS", "exceeded: " + "; ".join(over) if over else f"within {CAPS} for every replayed brief")
    return 1 if over else 0


if __name__ == "__main__":
    raise SystemExit(main())
