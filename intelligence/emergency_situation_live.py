"""Emergency Alerts: the situation product in the live collection loop (Captain, 9 Dec 2026: deliver, do not redesign).

The engine (``intelligence.emergency_situations``) and the renderers (``tools.emergency_alerts.situation_replay``) are the validated,
replayed ones; this module only runs them each collection cycle with real collection health, keeps their state between cycles, and
decides which legacy per-alert emails are replaced.

``EMERGENCY_SITUATION_MODE``:
  off      (default) nothing changes.
  shadow   each cycle runs the engine and writes the messages it WOULD send to a local directory (mode 700). No email, and the legacy
           emails continue exactly as before. This is live evidence with real per-cycle source health.
  live     the engine sends situation reports and escalation (I3) messages; the legacy per-alert emails for Watch and Act, Advice,
           non-critical Bureau warnings and non-Emergency-Warning updates are not sent (the alert is still marked as handled so
           nothing re-sends). Emergency Warning, Emergency Warning lifted, an escalation to Emergency Warning, Bureau critical
           warnings (major or moderate flood, cyclone, tsunami; a title such as "Minor to Moderate Flood" counts: conservative), feed-down and the daily digest keep their existing, proven send path.

Safety rules:
  * The step never raises into the collection loop; a failure is logged and counted, and in live mode the legacy suppression is
    withdrawn while the engine is failing (``healthy()``), so a fault can only produce MORE email, never less.
  * ``sources_ok`` is the sources whose fetch succeeded with a usable result this cycle; an incident of any other source is held,
    never lifted, and the report says which sources were not collected.
  * State is written atomically and survives a restart; an unreadable state starts empty and says so (warm-up: nothing already
    active is announced as new).
"""
from __future__ import annotations

import json
import logging
import os
from collections import Counter
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from intelligence import emergency_situations as es

log = logging.getLogger("emergency-situation-live")
MEL = ZoneInfo("Australia/Melbourne")
SITREP_TIMES = ("07:30", "12:30", "18:30")
LATE_SITREP = timedelta(hours=2)          # a slot missed by more than this is skipped, not sent late
_HOLD_TAGS = {"WA", "ADVICE", "BOM", "BOM-HIGH", "UPDATE"}
_FAIL_LIMIT = 2                           # consecutive failed cycles after which the suppression is withdrawn
_state_mem: dict = {"fails": 0, "cycles": 0, "last_ok": None}
_failed_slots: set = set()            # report slots whose send failed: retried even when late, with a "(delayed)" note
_unsaved: dict = {}                       # state that was acted on (emails sent) but could not be written: used by the next cycle in this process


class _SourceUnavailable(RuntimeError):
    """The alert store could not be read (HTTP error, timeout): an outage, not a problem with the saved state."""


class _SendFailed(RuntimeError):
    """A live send did not go out; not a state problem."""


def mode() -> str:
    value = (os.environ.get("EMERGENCY_SITUATION_MODE") or "off").strip().lower()
    return value if value in ("shadow", "live") else "off"


_STALE = timedelta(minutes=45)             # three missed 15-minute cycles


def healthy(now: datetime | None = None) -> bool:
    """The engine ran successfully in THIS process recently. After a restart, a stall or failures it is not healthy, so nothing is
    suppressed: the first cycle after a restart sends the legacy emails as before (more email, never less)."""
    last = _state_mem["last_ok"]
    if _state_mem["fails"] >= _FAIL_LIMIT or last is None:
        return False
    return ((now or datetime.now(timezone.utc)) - datetime.fromisoformat(last)) <= _STALE


def holds(tag: str | None, row: dict | None = None, *, to_emergency_warning: bool = False) -> bool:
    """True when a legacy per-alert email is replaced by the situation product (live mode, engine healthy, not critical)."""
    if mode() != "live" or not healthy() or tag not in _HOLD_TAGS:
        return False
    if not row:                                  # nothing to judge it by: send it
        return False
    if tag == "UPDATE" and to_emergency_warning:
        return False
    try:
        return not (_named_critical(row) or (es.is_bom(row) and es.bom_critical(row)))
    except Exception:  # noqa: BLE001 - cannot tell whether it is critical: send it
        return False


# Never held. Moderate flood is on this list by Captain recommendation for initial live operation (legacy keeps emailing it); reassess on
# operational evidence by removing it here.
_CRITICAL_NAMES = ("CYCLONE", "TSUNAMI", "MAJOR FLOOD", "MODERATE FLOOD")


def _named_critical(row: dict) -> bool:
    """Any product that names a cyclone, tsunami, major or moderate flood is never held, whatever the engine's own critical test says."""
    text = " ".join(str(row.get(k) or "") for k in ("headline", "title", "alert_type", "event", "cap_event", "type", "product")).upper()
    return any(n in text for n in _CRITICAL_NAMES)


def _dir(name: str) -> Path:
    base = Path(os.environ.get("EMERGENCY_SITUATION_DIR") or "/var/lib/tjrhq/emergency-situations")
    path = base / name
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(path, 0o700)
    return path


def _dump(policy: es.ImmediatePolicy) -> dict:
    return {"tier": policy.tier, "ew_sit": policy.ew_sit, "seen_bom_critical": sorted(policy.seen_bom_critical), "sit_band": policy.sit_band,
            "sit_jur": {k: sorted(v) for k, v in policy.sit_jur.items()}, "last_i3": {k: v.isoformat() for k, v in policy.last_i3.items()},
            "inc_sit": policy.inc_sit, "inc_source": policy.inc_source, "absent": policy.absent}


def _aware(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _load(policy: es.ImmediatePolicy, data: dict) -> None:
    policy.tier = {k: int(v) for k, v in (data.get("tier") or {}).items()}
    policy.ew_sit = dict(data.get("ew_sit") or {})
    policy.seen_bom_critical = set(data.get("seen_bom_critical") or [])
    policy.sit_band = {k: int(v) for k, v in (data.get("sit_band") or {}).items()}
    policy.sit_jur = {k: set(v) for k, v in (data.get("sit_jur") or {}).items()}
    policy.last_i3 = {k: _aware(v) for k, v in (data.get("last_i3") or {}).items()}
    policy.inc_sit = dict(data.get("inc_sit") or {})
    policy.inc_source = dict(data.get("inc_source") or {})
    policy.absent = {k: int(v) for k, v in (data.get("absent") or {}).items()}


def read_state(path: Path) -> dict | None:
    """None for no state or an unreadable one; an unreadable file is moved aside so it is never re-read (warm start)."""
    try:
        data = json.loads(path.read_text())
        if not isinstance(data, dict) or not _well_formed(data):
            raise TypeError("state is not a usable object")
        return data
    except FileNotFoundError:
        return None
    except (OSError, ValueError, TypeError):
        try:
            os.replace(path, path.with_name(f"{path.name}.bad-{datetime.now(timezone.utc):%Y%m%dT%H%M%S}"))
        except OSError:
            pass
        log.error("[emergency-situation] state unreadable; moved aside, warm start")
        return None


def _well_formed(state: dict) -> bool:
    """A readable JSON object whose fields have the shapes the cycle uses; anything else is treated as corrupt (moved aside, warm start)."""
    try:
        _load(es.ImmediatePolicy({}), state.get("policy") or {})
        return (isinstance(state.get("inc_state") or {}, dict) and isinstance(state.get("pending") or [], list)
                and isinstance(state.get("last_row") or {}, dict) and isinstance(state.get("prev_report") or {}, dict)
                and isinstance(state.get("last_slot"), (str, type(None)))
                and isinstance(state.get("retry") or [], list) and all(isinstance(x, str) for x in (state.get("retry") or [])) and isinstance(state.get("at") or "", str)
                and all(isinstance(v, list) and len(v) == 2 for v in (state.get("inc_state") or {}).values()))
    except Exception:  # noqa: BLE001 - any shape error means unusable
        return False


def _quarantine_state() -> None:
    path = _dir("state") / "state.json"
    try:
        os.replace(path, path.with_name(f"{path.name}.bad-{datetime.now(timezone.utc):%Y%m%dT%H%M%S}"))
        log.error("[emergency-situation] repeated cycle failures: saved state moved aside, next cycle warm-starts")
    except OSError:
        pass


def write_state(path: Path, state: dict) -> None:
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        json.dump(state, fh)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def sources_ok(results: dict) -> set[str]:
    """Sources collected successfully this cycle: not errored, not skipped, not blocked."""
    return {k for k, v in results.items() if isinstance(v, dict) and not k.startswith("_") and not v.get("error")
            and not v.get("skipped") and not v.get("blocked")}


def _slot(now: datetime) -> datetime | None:
    """Most recent report slot (Melbourne) at or before ``now``, or None."""
    local = now.astimezone(MEL)
    slots = [datetime.combine(local.date() - timedelta(days=d), time.fromisoformat(t), tzinfo=MEL)
             for d in (0, 1) for t in SITREP_TIMES]
    return max((s for s in slots if s <= local), default=None)


def progress(sits: list[es.Situation], prev: dict[str, dict], title) -> tuple[dict, dict, dict]:
    """Same comparison as the replay: (progression text per situation, change counts, state to keep)."""
    cur = {s.key: {"level": s.level, "band": s.exposure.band, "tiers": s.tier_counts(), "incidents": sorted(i.key for i in s.incidents),
                   "title": title(s)} for s in sits if s.level != es.MONITOR}
    prog: dict = {}
    counts: Counter = Counter()
    matched: set[str] = set()
    rank = {es.MONITOR: 0, es.SERIOUS: 1, es.CRITICAL: 2}
    for s in sits:
        if s.level == es.MONITOR:
            continue
        mine = set(cur[s.key]["incidents"])
        pk = next((k for k, p in prev.items() if k not in matched and (k == s.key or mine & set(p["incidents"]))), None)
        if pk is None:
            prog[s.key] = "new"
            counts["new"] += 1
            continue
        matched.add(pk)
        p = prev[pk]
        if rank[s.level] > rank[p["level"]]:
            prog[s.key] = f"escalated from {p['level']} to {s.level}"
            counts["escalated"] += 1
        elif rank[s.level] < rank[p["level"]]:
            prog[s.key] = f"eased from {p['level']} to {s.level}"
            counts["eased"] += 1
        else:
            added, gone = len(mine - set(p["incidents"])), len(set(p["incidents"]) - mine)
            prog[s.key] = f"{added} warning(s) added, {gone} ended" if added or gone else "unchanged"
            counts["changed"] += bool(added or gone)
    ended = [prev[k]["title"] for k in prev if k not in matched]
    counts["ended"] = len(ended)
    prog["_ended"] = ended
    return prog, dict(counts), cur


def cycle(results: dict, *, now: datetime | None = None, read_rows=None, send=None) -> dict:
    """One collection cycle. Never raises. ``read_rows()`` returns the active alert rows; ``send(subject, html)`` emails (live only)."""
    now = now or datetime.now(timezone.utc)
    out = {"mode": mode(), "ok": True}
    if out["mode"] == "off":
        return out
    try:
        out.update(_cycle(results, now, read_rows, send))
        _state_mem.update(fails=0, last_ok=now.isoformat())
    except Exception as exc:  # noqa: BLE001 - the collection loop must never be broken by the situation product; counted, logged, suppression withdrawn
        _state_mem["fails"] += 1
        out.update(ok=False, error=type(exc).__name__)
        if _state_mem["fails"] >= _FAIL_LIMIT and not isinstance(exc, (_SendFailed, _SourceUnavailable, OSError)):
            _quarantine_state()                 # consecutive engine failures that are not sends or disk: the saved state may be poisoned
        log.error("[emergency-situation] cycle failed (%s); consecutive failures %d", type(exc).__name__, _state_mem["fails"])
    _state_mem["cycles"] += 1
    return out


def _cycle(results: dict, now: datetime, read_rows, send) -> dict:
    from core.platform import alert_email
    from tools.emergency_alerts import situation_replay as sr

    state_path = _dir("state") / "state.json"
    outbox = _dir("outbox")
    state = read_state(state_path)
    _failed_slots.update((state or {}).get("retry") or [])
    held = _unsaved.get(str(state_path))
    if held and (state is None or str(held.get("at") or "") >= str(state.get("at") or "")):
        state = held                            # a send succeeded but the write failed: continue from what was sent, so nothing is sent twice
    exposure = sr.load_ref(os.environ.get("EMERGENCY_EXPOSURE_REF") or str(Path(__file__).resolve().parents[1] / "data" / "reference" / "exposure_ref.csv"))
    policy = es.ImmediatePolicy(exposure)
    warm = state is None
    if state:
        _load(policy, state.get("policy") or {})
    try:
        rows = read_rows()
    except Exception as exc:  # any read failure is an outage; the saved state is not suspected
        raise _SourceUnavailable(type(exc).__name__) from exc
    ok = sources_ok(results)
    deliveries = policy.step(now, rows, ok)
    sits = es.situations(rows, exposure)
    by_key = {s.key: s for s in sits}
    inc_to_sit = {i.key: s for s in sits for i in s.incidents}
    # per-incident changes since the last report (the Cowork records)
    inc_state: dict = (state or {}).get("inc_state") or {}
    pending: list = (state or {}).get("pending") or []
    current, last_row = {}, {k: v for k, v in ((state or {}).get("last_row") or {}).items()}
    for s in sits:
        for i in s.incidents:
            current[i.key] = [i.tier, s.key]
            before = inc_state.get(i.key)
            change = None if warm else ("new" if before is None else "escalated" if es.TIER_RANK.get(i.tier, 0) > es.TIER_RANK.get(before[0], 0)
                                        else "downgraded" if es.TIER_RANK.get(i.tier, 0) < es.TIER_RANK.get(before[0], 0) else None)
            last_row[i.key] = i.lead
            if change:
                pending.append([i.lead, s.key, change])
    for k in set(inc_state) - set(current):
        if k in last_row and sources_ok_for(policy, k, ok):
            pending.append([last_row[k], inc_state[k][1], "lifted"])
        elif k in last_row:
            current[k] = inc_state[k]          # its source was not collected this cycle: held as last seen, not lifted
    pending = pending[-200:]
    last_row = {k: v for k, v in last_row.items() if k in current}      # only incidents still active or held; the file stays bounded
    sent = {"immediate": 0, "sitrep": 0}
    send_failed = False
    live = mode() == "live"
    # situation escalation (I3) is the engine's own message in live mode; I1/I2/I4 stay on the legacy path and are only logged here
    for group in es.immediate_messages(deliveries):
        parts = []
        for d in group:
            sit = inc_to_sit.get(d.incident or "") or by_key.get(d.situation or "")
            inc_rows = [r for r in rows if es.incident_key(r) == d.incident]
            parts.append(sr.render_immediate(d, sit, inc_rows, None))
        subject = parts[0][0] if len(parts) == 1 else f"{parts[0][0]} (+{len(parts) - 1} more in this message)"
        page = sr._page(subject, "<hr>".join(b for _, b in parts))
        stem = f"{now.astimezone(MEL):%Y%m%d-%H%M}-{sr.RULE_TAG[group[0].rule]}"
        (outbox / f"{stem}.html").write_text(page)
        os.chmod(outbox / f"{stem}.html", 0o600)
        if live and send and all(d.rule == "I3" for d in group):
            if _safe_send(send, subject, page):
                sent["immediate"] += 1
            else:
                send_failed = True
    slot = _slot(now)
    last_slot = state.get("last_slot") if state else None
    if slot and (last_slot is None or slot.isoformat() > last_slot):
        retry = slot.isoformat() in _failed_slots
        late = now.astimezone(MEL) - slot > LATE_SITREP and not retry
        prog, counts, cur = progress([s for s in sits], (state or {}).get("prev_report") or {}, sr.title)
        quiet = not any(counts.values())
        due = not late and not warm and (slot.hour < 10 or not quiet)
        if due:
            missing = sorted((set(es_sources(rows)) - ok) | failed_sources(results))
            records = [(r, sk, ch) for r, sk, ch in pending]
            subject, body = sr.render_sitrep(slot, sits, prog, counts, quiet, records)
            if retry:
                subject += " (delayed)"
                body = "<p><b>Delayed:</b> this report could not be sent at its usual time.</p>" + body
            if missing:
                body += ("<p><b>Collection:</b> " + ", ".join(missing) + " could not be collected in the latest cycle; their incidents are "
                         "held as last seen, not reported ended.</p>")
            page = sr._page(subject, body)
            stem = f"{slot:%Y%m%d-%H%M}-SITREP"
            (outbox / f"{stem}.html").write_text(page)
            os.chmod(outbox / f"{stem}.html", 0o600)
            with (outbox / f"{stem}.records.jsonl").open("w") as att:
                for row, sk, ch in records:
                    rec = {**es.parse_header_blocks(alert_email.fields_block(es.cowork_notice(row, ch), row))[0],
                           **es.cowork_extra(sk, es.incident_key(row), ch, "sitrep")}
                    att.write(json.dumps(rec) + "\n")
            os.chmod(outbox / f"{stem}.records.jsonl", 0o600)
            if live and send:
                if _safe_send(send, subject, page):
                    sent["sitrep"] += 1
                    _failed_slots.difference_update({x for x in _failed_slots if x <= slot.isoformat()})
                else:
                    send_failed = True
                    _failed_slots.add(slot.isoformat())
            if not send_failed:
                pending = []
        if not send_failed:                       # a failed send leaves the slot due and the state unchanged: retried next cycle
            state_prev = cur
            last_slot = slot.isoformat()
        else:
            state_prev = (state or {}).get("prev_report") or {}
    else:
        state_prev = (state or {}).get("prev_report") or {}
    if send_failed and state is not None:         # the retry marker survives a restart; the rest of the state is unchanged
        try:
            write_state(state_path, {**state, "retry": sorted(_failed_slots)})
        except Exception:  # noqa: BLE001 - best effort; the in-memory marker still applies
            log.error("[emergency-situation] could not persist the retry marker")
    if send_failed:                               # at-least-once: nothing is recorded as sent that was not; counted as a failed cycle
        raise _SendFailed("a live send failed; state not advanced")
    record = {"retry": sorted(_failed_slots), "policy": _dump(policy), "inc_state": current, "pending": pending, "last_row": last_row,
              "last_slot": last_slot, "prev_report": state_prev, "at": now.isoformat()}
    try:
        write_state(state_path, record)
    except Exception:
        _unsaved[str(state_path)] = record      # emails already sent are remembered in memory; after a restart the disk state is the last good one, so a report slot still inside 2 h can be sent once more (bounded duplicate, never a loss)
        raise
    _unsaved.pop(str(state_path), None)
    return {"rows": len(rows), "sources_ok": len(ok), "sources_held": len(set(policy.inc_source.values()) - ok - {""}),
            "deliveries": dict(Counter(d.rule for d in deliveries)), "sent": sent, "warm_start": warm}


def _safe_send(send, subject: str, page: str) -> bool:
    try:
        return bool(send(subject, page))
    except Exception:  # noqa: BLE001 - a raising sender is a failed send, retried like any other
        log.error("[emergency-situation] send raised; treated as failed")
        return False


def failed_sources(results: dict) -> set[str]:
    """Sources the collection itself reports as failed, skipped or blocked this cycle (whether or not they still have active rows)."""
    return {k for k, v in results.items() if isinstance(v, dict) and not k.startswith("_") and (v.get("error") or v.get("skipped") or v.get("blocked"))}


def es_sources(rows: list[dict]) -> list[str]:
    return [str(r.get("source_key")) for r in rows if r.get("source_key")]


def sources_ok_for(policy: es.ImmediatePolicy, key: str, ok: set[str]) -> bool:
    """An incident that disappeared counts as ended only when its source was collected this cycle."""
    return policy.inc_source.get(key, "") in ok or key not in policy.inc_source
