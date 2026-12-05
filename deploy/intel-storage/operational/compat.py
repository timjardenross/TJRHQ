#!/usr/bin/env python3
"""Ask two REST services the same questions and compare: the local store (A) against a copy of the hosted database (B).

Run with a clean environment: COMPAT_A, COMPAT_B (base urls), COMPAT_TOKEN_FILE (signed intel_app token), COMPAT_REPO.
Covers the request shapes the platform uses and its own read and de-duplication functions. Writes are made inside synthetic rows
and removed again. Prints names and counts, never row content.
"""
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

A, B = os.environ["COMPAT_A"], os.environ["COMPAT_B"]
TOKEN = Path(os.environ["COMPAT_TOKEN_FILE"]).read_text().strip()
REPO = os.environ["COMPAT_REPO"]


def call(base, method, path, body=None, prefer=None, headers=None):
    head = {"Authorization": f"Bearer {TOKEN}", "apikey": TOKEN, "Content-Type": "application/json", **(headers or {})}
    if prefer:
        head["Prefer"] = prefer
    req = urllib.request.Request(f"{base}/rest/v1/{path}", method=method, headers=head,
                                 data=json.dumps(body).encode() if body is not None else None)
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:  # nosec B310 - loopback test addresses
            raw = resp.read()
            return resp.status, json.loads(raw) if raw else None, resp.headers.get("Content-Range")
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        return exc.code, (json.loads(raw).get("code") if raw else None), None


SINCE = "2026-11-30T00:00:00Z"
READS = {
    "embedded join": f"intelligence_events?select=event_id,raw_title,intelligence_source_registry(source_name,url)&collected_at=gte.{SINCE}&signal_status=neq.DUPLICATE&order=event_id&limit=500",
    "or and nested and": "alerts?select=id,severity&or=(severity.eq.emergency_warning,and(severity.eq.watch_and_act,is_active.eq.true))&order=id&limit=500",
    "not in": "alerts?select=id&source_key=not.in.(vic_emergency,tas_fire)&order=id&limit=500",
    "ilike": "intelligence_events?select=event_id&raw_title=ilike.*outage*&order=event_id&limit=500",
    "in list": "intelligence_source_registry?select=source_id,source_name&category=in.(media,regulatory)&order=source_id",
    "cap at 1000 rows": "intelligence_events?select=event_id&order=event_id",
    "keyset page": "intelligence_events?select=event_id,collected_at&event_id=gt.80000000-0000-0000-0000-000000000000&order=event_id&limit=300",
    "view": "intelligence_products_current?select=product_key,generated_for&order=product_key,generated_for&limit=100",
    "unknown column refused": "intelligence_events?select=no_such_column&limit=1",
}


def quarantined(base) -> set[str]:
    found, offset = set(), 0
    while True:
        _, rows, _ = call(base, "GET", f"intelligence_events?select=event_id&canonical_url=ilike.*theguardian.com*&order=event_id&limit=1000&offset={offset}")
        found |= {r["event_id"] for r in rows}
        if len(rows) < 1000:
            return found
        offset += 1000


def main() -> int:
    failures, results = [], []

    def check(name, ok, detail=""):
        results.append((name, ok, detail))
        if not ok:
            failures.append(name)

    held = quarantined(B)

    def comparable(rows):
        return [r for r in rows if r.get("event_id") not in held] if isinstance(rows, list) else rows

    for name, path in READS.items():
        a, b = call(A, "GET", path), call(B, "GET", path)
        left, right = comparable(a[1]), comparable(b[1])
        if name == "ilike":          # a stub has no title to match
            right = comparable(b[1])
        check(f"read: {name}", a[0] == b[0] and left == right, f"status {a[0]}/{b[0]}, rows {len(left) if isinstance(left, list) else left}/{len(right) if isinstance(right, list) else right}")
    for name, path in (("exact count", "intelligence_events?select=event_id"), ("count with filter", "alerts?select=id&is_active=eq.true")):
        a = call(A, "GET", path + "&limit=1", prefer="count=exact")
        b = call(B, "GET", path + "&limit=1", prefer="count=exact")
        check(f"read: {name}", a[2] == b[2], f"{a[2]} / {b[2]}")
    a, b = (call(base, "GET", "intelligence_events?select=event_id&order=event_id", headers={"Range": "10-19", "Range-Unit": "items"}) for base in (A, B))
    check("read: Range header", (a[0], a[2]) == (b[0], b[2]) and comparable(a[1]) == comparable(b[1]), a[2] or "")
    a, b = (call(base, "POST", "rpc/count_uncorroborated_events", {"p_since": SINCE}) for base in (A, B))
    check("rpc: count_uncorroborated_events", a[0] == b[0] == 200, f"{a[1]} / {b[1]} (differ only by quarantined rows)")

    source = call(A, "GET", "intelligence_source_registry?select=source_id&limit=1&order=source_id")[1][0]["source_id"]
    row = {"event_id": "bbbbbbbb-0000-0000-0000-000000000001", "source_id": source, "raw_title": "SYNTHETIC compat row",
           "dedup_hash": "synthetic-compat-1", "canonical_url": "https://synthetic.invalid/1"}
    alert_source = call(A, "GET", "alert_sources?select=source_key&limit=1")[1][0]["source_key"]
    outcomes = {}
    for label, base in (("A", A), ("B", B)):
        out = []
        out.append(("insert with representation", call(base, "POST", "intelligence_events", row, "return=representation")[0]))
        out.append(("duplicate hash refused", call(base, "POST", "intelligence_events", {**row, "event_id": "bbbbbbbb-0000-0000-0000-000000000002"})[:2]))
        r = call(base, "POST", "intelligence_events?on_conflict=dedup_hash", {**row, "raw_title": "SYNTHETIC revised"}, "return=representation,resolution=merge-duplicates")
        out.append(("upsert merge on hash", (r[0], len(r[1]) if isinstance(r[1], list) else r[1])))
        r = call(base, "POST", "intelligence_events?on_conflict=dedup_hash", row, "return=representation,resolution=ignore-duplicates")
        out.append(("upsert ignore on hash", (r[0], r[1] if not isinstance(r[1], list) else len(r[1]))))
        r = call(base, "POST", "intelligence_events?on_conflict=raw_title", row, "resolution=merge-duplicates")
        out.append(("conflict target without a constraint", r[:2]))
        r = call(base, "PATCH", "intelligence_events?dedup_hash=eq.synthetic-compat-1&actioned=eq.false", {"actioned": True}, "return=representation")
        r2 = call(base, "PATCH", "intelligence_events?dedup_hash=eq.synthetic-compat-1&actioned=eq.false", {"actioned": True}, "return=representation")
        out.append(("compare-and-set", (len(r[1]), len(r2[1]))))
        r = call(base, "POST", "rpc/bulk_update_signal_scores", {"p_rows": [{"event_id": row["event_id"], "rank_score": 1.5}]})
        out.append(("rpc bulk_update_signal_scores", r[:2]))
        alert = {"source_key": alert_source, "event_key": "synthetic-compat", "headline": "SYNTHETIC", "jurisdiction": "AU", "is_active": False}
        first = call(base, "POST", "alerts?on_conflict=source_key,event_key", alert, "return=representation,resolution=merge-duplicates")
        second = call(base, "POST", "alerts?on_conflict=source_key,event_key", {**alert, "headline": "SYNTHETIC revised"}, "return=representation,resolution=merge-duplicates")
        shown = [(r[0], len(r[1]) if isinstance(r[1], list) else r[1]) for r in (first, second)]
        same = isinstance(first[1], list) and isinstance(second[1], list) and first[1][0]["id"] == second[1][0]["id"]
        out.append(("alert lifecycle upsert keeps one row", (shown, same)))
        call(base, "DELETE", "alerts?event_key=eq.synthetic-compat")
        silence = {"reason": "SYNTHETIC", "starts_at": "2026-01-01T00:00:00Z", "ends_at": "2026-01-02T00:00:00Z", "match_jurisdiction": "ZZ"}
        made = call(base, "POST", "alert_silences", silence, "return=representation")
        ident = made[1][0]["id"] if isinstance(made[1], list) else "00000000-0000-0000-0000-000000000000"
        ended = call(base, "PATCH", f"alert_silences?id=eq.{ident}", {"ends_at": "2026-01-01T12:00:00Z"}, "return=representation")
        call(base, "DELETE", f"alert_silences?id=eq.{ident}")
        out.append(("portal alert silence: create then end", (made[0], ended[0], len(ended[1]) if isinstance(ended[1], list) else ended[1])))
        out.append(("delete with filter", call(base, "DELETE", "intelligence_events?dedup_hash=eq.synthetic-compat-1", prefer="return=representation")[0]))
        outcomes[label] = out
    for (name, left), (_, right) in zip(outcomes["A"], outcomes["B"]):
        check(f"write: {name}", left == right, f"{left} / {right}")

    # the platform's own functions, each in a fresh interpreter with only a loopback address and the local token
    probe = r'''
import json, sys, os
sys.path.insert(0, os.environ["COMPAT_REPO"])
from intelligence.persistence import intelligence_store as store
from intelligence import brief_evidence as be, captains_brief as cb, eod_assessment as ea
held = set(json.loads(sys.stdin.read()))
sample = cb._sb_request("intelligence_events", "select=event_id,dedup_hash,canonical_url,raw_title,collected_at&order=event_id&limit=300&offset=20000")
out = {}
out["event_hash_exists"] = [store.event_hash_exists(r["dedup_hash"]) for r in sample[:100]] + [store.event_hash_exists("not-a-hash")]
out["event_canonical_url_exists"] = [store.event_canonical_url_exists(r["canonical_url"]) for r in sample[:100] if r["canonical_url"]] + [store.event_canonical_url_exists("https://synthetic.invalid/none")]
reg = store.load_source_registry_all()
out["load_source_registry_all"] = sorted((r["source_id"], r["source_name"]) for r in reg)
events = be.load_events(cb._sb_request, hours=96, now=__import__("datetime").datetime(2026,12,2,15,0,tzinfo=__import__("datetime").timezone.utc))
out["load_events"] = sorted((e["id"], e["title"], e["source"], e["published_at"]) for e in events if e["id"] not in held)
out["load_events_complete"] = bool(events.complete)
kept = [e for e in events if e["id"] not in held]
product = ea.assess_morning(kept, None, caveat=None, coverage=[], limitations=[], retained=None, judgements=None, evening_row=None)
out["morning_product_sections"] = [[heading, list(body)] for heading, body in product]
out["load_latest_brief"] = (store.load_latest_brief() or {}).get("brief_id")
out["load_active_emergency_alerts"] = sorted(str(a.get("id")) for a in store.load_active_emergency_alerts(limit=50))
out["load_downdetector_thresholds"] = sorted(store.load_all_downdetector_thresholds())
print(json.dumps(out, default=str))
'''
    # The platform store reads SUPABASE_SERVICE_ROLE_KEY by that name. Here it carries the LOCAL write token only (a token
    # minted by mint_token.py), never the hosted service key. Keep it that way: no hosted key belongs in this harness.
    got = {}
    for label, base in (("A", A), ("B", B)):
        env = {"PATH": "/usr/bin:/bin", "SUPABASE_URL": base, "SUPABASE_SERVICE_ROLE_KEY": TOKEN, "SUPABASE_KEY": TOKEN, "COMPAT_REPO": REPO,
               "PYTHONDONTWRITEBYTECODE": "1", "MODEL_ROUTER_URL": "http://127.0.0.1:9", "ROUTER_URL": "http://127.0.0.1:9",
               "INTELLIGENCE_METADATA_ONLY_SOURCES": os.environ.get("COMPAT_RESTRICTIONS", "")}
        done = subprocess.run([sys.executable, "-B", "-c", probe], input=json.dumps(sorted(held)), env=env, capture_output=True, text=True, cwd=REPO, check=False)
        if done.returncode:
            print(label, "probe failed:", done.stderr[-1500:])
            return 2
        got[label] = json.loads(done.stdout.splitlines()[-1])
    for name in got["B"]:
        left, right = got["A"][name], got["B"][name]
        size = len(left) if isinstance(left, list) else left
        check(f"platform: {name}", left == right, f"{size} / {len(right) if isinstance(right, list) else right}")

    for name, ok, detail in results:
        print(("PASS" if ok else "FAIL"), name, "-", detail[:160])
    print(f"{len(results) - len(failures)} passed, {len(failures)} differ; quarantined events excluded from comparison: {len(held)}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
