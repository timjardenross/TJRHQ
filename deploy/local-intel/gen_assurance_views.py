"""Generate the restricted-assurance SQL (revision B) from the authoritative rights configuration. FAIL CLOSED.

Text (raw_title, canonical_url) is exposed through assurance views ONLY for sources that are (a) on the reviewed public-source
allowlist (config/judgement_source_allowlist.json), (b) not in the runtime metadata-only list (INTELLIGENCE_METADATA_ONLY_SOURCES),
and (c) not in the runtime paused list (INTELLIGENCE_PAUSED_SOURCES). If any input is missing or unreadable, no SQL is generated.
Usage: python3 gen_assurance_views.py <allowlist.json> <scheduler-effective-env.txt> <out.sql>
The env file is the output of: systemctl show intelligence-scheduler.service -p Environment --value (shlex-quoted tokens).
"""
import json
import shlex
import sys
from pathlib import Path

_TEMPLATE = """-- Restricted assurance views, REVISION B (generated; $count text-eligible source ids). Owner-run. NOT executed here.
-- Generated from the allowlist and the runtime rights variables by gen_assurance_views.py. Fail closed: a source not listed in
-- TEXT_IDS never exposes raw_title or canonical_url (returns NULL). Rights changes require regeneration and a new review.
begin;
create or replace view public.assurance_events_v with (security_barrier = true) as
select event_id, source_id, collected_at, published_at, event_type, rank_score, suppressed, disposition, brief_id,
       case when source_id::text in ($ids) then raw_title else null end as raw_title,
       case when source_id::text in ($ids) then canonical_url else null end as canonical_url
from public.intelligence_events;
create or replace view public.assurance_sources_v with (security_barrier = true) as
select source_id, source_name, category, active, priority_rank, source_type, jurisdiction
from public.intelligence_source_registry;
create or replace view public.assurance_source_health_v with (security_barrier = true) as
select health_id, source_id, checked_at, status, items_retrieved, http_status, content_valid
from public.intelligence_source_health;
commit;
"""


def fail(msg):
    print(f"FAIL CLOSED: {msg}", file=sys.stderr)
    sys.exit(2)


def main(allow_path, env_path, out_path):
    try:
        allow = json.loads(Path(allow_path).read_text(encoding="utf-8"))["sources"]
    except Exception as exc:  # noqa: BLE001 - any read problem stops generation
        fail(f"allowlist unreadable ({type(exc).__name__})")
    try:
        env = {}
        for tok in shlex.split(Path(env_path).read_text(encoding="utf-8")):
            if "=" in tok:
                k, v = tok.split("=", 1)
                env[k] = v
        metadata = {x.strip() for x in env["INTELLIGENCE_METADATA_ONLY_SOURCES"].split(",") if x.strip()}
        paused = {x.strip() for x in env["INTELLIGENCE_PAUSED_SOURCES"].split(",") if x.strip()}
    except KeyError as exc:
        fail(f"runtime rights variable missing: {exc}")
    except Exception as exc:  # noqa: BLE001
        fail(f"runtime rights unreadable ({type(exc).__name__})")
    if not allow or not paused:
        fail("empty rights input")
    text_ids = sorted(sid for sid, name in allow.items() if sid not in metadata and name not in paused)
    if not text_ids:
        fail("no text-eligible sources after rights filtering")
    import re
    if not all(re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", i) for i in text_ids):
        fail("source id is not a UUID; refusing to embed it")
    # values are UUIDs validated above from the reviewed allowlist; output is DDL for owner review
    ids_sql = ",".join("'" + i + "'" for i in text_ids)
    from string import Template
    sql = Template(_TEMPLATE).substitute(ids=ids_sql, count=len(text_ids))
    Path(out_path).write_text(sql, encoding="utf-8")
    print(f"generated: text-eligible={len(text_ids)} metadata-only={len(metadata)} paused={len(paused)}")


if __name__ == "__main__":
    if len(sys.argv) != 4:
        fail("usage")
    main(*sys.argv[1:])
