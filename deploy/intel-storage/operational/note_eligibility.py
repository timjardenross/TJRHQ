#!/usr/bin/env python3
"""Which intelligence notes may live in the local intelligence store, and which stay hosted and personal.

One rule, two enforcement points that must agree:
  * SQL: ELIGIBLE_SQL is the predicate of the view public.intelligence_notes_eligible (notes_eligible.sql) and of the copy that
    migrate.py makes (only eligible rows are ever loaded locally). It is generated from the constants below, so the two cannot drift.
  * Python: decide() applies the same rule to a row (or to a write body) in local_guard.refuses_note_write, before anything is
    forwarded. This is defence in depth; the view's WITH CHECK OPTION is the backstop.

Hosted intelligence_notes keeps every row (personal Captain's log, notebook, manual captures and all promoted captures) and keeps
the existing hosted interface. Only eligible rows are copied to the local store.

Classification is by content and provenance, never by which worker wrote the row:
  * research and reference notes: must pass the common checks below (rollback rule of 5 Dec, extended to reference).
  * mission and decision notes: must also carry capture provenance (captured_item_id, source_channel and promotion_reason, as
    written by enrichment_worker._promote_to_intelligence_note). A mission or decision note with no provenance (a manual form entry)
    is not eligible.
  * every class: classification must be one of the four; source must be present and not personal; source_url must be null (links
    wait for the publisher rule); the source channel must not be personal, health or capacity; no personal, health, body, capacity,
    publisher, syndicated, reproduced or restricted tag; and the title, body and triage summary must not match the content screen
    (personal, health, capacity or publisher terms). The screen is a conservative keyword list: a false match keeps a row hosted
    (fail closed); a missed personal note is a residual that the Captain must review.
"""
from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

NOTES_ELIGIBLE_NAME = "intelligence_notes_eligible"

CLASSES = ("research", "reference", "mission", "decision")
PROVENANCE_FREE = ("research", "reference")          # classes whose rule needs no capture provenance
PERSONAL_SOURCES = ("personal", "health", "capacity")
PERSONAL_TAGS = ("personal", "health", "body", "capacity", "restricted")
PUBLISHER_TAGS = ("publisher", "syndicated", "reproduced")
EXCLUDED_TAGS = PERSONAL_TAGS + PUBLISHER_TAGS
CONTENT_TERMS = (
    "health", "medical", "medication", "medications", "diagnosis", "symptom", "symptoms", "injury", "physio",
    "physiotherapy", "doctor", "sleep", "weight", "mood", "therapy", "therapist", "burnout", "capacity", "recovery pulse",
    "family", "birthday", "personal", "private", "partner", "guardian",
)
# Same alternation in PostgreSQL (~*, case-insensitive ARE: \Z is end of string) and Python (re.IGNORECASE, \Z).
CONTENT_PATTERN = r"(^|[^a-z])(" + "|".join(CONTENT_TERMS) + r")([^a-z]|\Z)"
PROVENANCE_KEYS = ("captured_item_id", "source_channel", "promotion_reason")
NOTE_FIELDS = ("classification", "source", "source_url", "tags", "metadata", "title", "raw_content", "triage_summary")


def _in(values: tuple[str, ...]) -> str:
    for value in values:
        if "'" in value or "\\" in value:
            raise ValueError(f"unsafe literal in eligibility rule: {value!r}")
    return "(" + ", ".join(f"'{v}'" for v in values) + ")"


ELIGIBLE_SQL = (
    f"classification in {_in(CLASSES)} "
    f"and source is not null and lower(source) not in {_in(PERSONAL_SOURCES)} "
    "and source_url is null "
    f"and coalesce(lower(metadata->>'source_channel'), '') not in {_in(PERSONAL_SOURCES)} "
    f"and (classification in {_in(PROVENANCE_FREE)} or ("
    + " and ".join(f"metadata->>'{key}' is not null" for key in PROVENANCE_KEYS)
    + ")) "  # nosec B608 - literals come from the constants above (checked by _in), never from input
    f"and not exists (select 1 from unnest(tags) as u(tag) where lower(u.tag) in {_in(EXCLUDED_TAGS)}) "
    "and not (coalesce(title, '') || ' ' || coalesce(raw_content, '') || ' ' || coalesce(triage_summary, '') "
    f"~* '{CONTENT_PATTERN}')"  # nosec B608 - literals come from the constants above (checked by _in), never from input
)

_CONTENT = re.compile(CONTENT_PATTERN, re.IGNORECASE)


def decide(row: Mapping[str, Any]) -> str:
    """Return 'eligible', or the first reason the row is not eligible. Mirrors ELIGIBLE_SQL term for term."""
    if row.get("classification") not in CLASSES:
        return "class"
    source = row.get("source")
    if not isinstance(source, str):
        return "source-missing"
    if source.lower() in PERSONAL_SOURCES:
        return "personal-source"
    if row.get("source_url") is not None:
        return "source-url"
    meta = row.get("metadata")
    meta = meta if isinstance(meta, dict) else {}
    channel = meta.get("source_channel")
    if str(channel if channel is not None else "").lower() in PERSONAL_SOURCES:
        return "personal-channel"
    if row["classification"] not in PROVENANCE_FREE and not all(meta.get(k) is not None for k in PROVENANCE_KEYS):
        return "no-provenance"
    tags = row.get("tags") or []
    if not isinstance(tags, (list, tuple)):
        return "tags"
    if any(str(t).lower() in EXCLUDED_TAGS for t in tags):
        return "tag"
    text = " ".join(str(row.get(k) or "") for k in ("title", "raw_content", "triage_summary"))
    if _CONTENT.search(text):
        return "content"
    return "eligible"


def is_eligible(row: Mapping[str, Any]) -> bool:
    return decide(row) == "eligible"
