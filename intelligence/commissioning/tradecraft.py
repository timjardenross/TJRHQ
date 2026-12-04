"""Purposes, epistemic labels and the rules a finding must meet before it is written to memory."""
from __future__ import annotations

import re
import uuid

from intelligence import collection_permissions as permissions
from intelligence.commissioning.config import Refused

PURPOSES = {
    "verification": "Establish whether the claim is supported; seek the primary record and any contradiction.",
    "explanatory": "Explain why it happened; test at least one alternative explanation.",
    "exploratory": "Map the unfamiliar question; say what is not known and where evidence would be.",
    "connective": "Test relationships across subjects and systems; a link is a hypothesis until shown.",
    "anticipatory": "Examine possible developments; give indicators, and no number without a stated basis.",
    "adversarial": "Try to disprove the standing judgement or assumption; do not be contrary for effect.",
    "developmental": "Widen understanding; mark what is transferable and what is speculative.",
}
# doctrine class -> the existing wording it is shown with
LABELS = {
    "established_fact": "Verified fact",
    "reported_claim": "Reported",
    "analytical_judgement": "Assessment (judgement)",
    "hypothesis": "Untested explanation (hypothesis)",
    "forecast": "Implications (forecast, not fact)",
    "open_question": "To verify",
}
# the reasons for which a first argument may change once the stated position has been seen
CHANGE_REASONS = ("new_evidence", "corrected_reasoning", "factual_correction", "failed_assumption")
_MAX = 600


def text(value, what: str, limit: int = _MAX) -> str:
    """Bounded, single-spaced text that is safe to keep. Personal health content, or a failed screen, is refused."""
    if not isinstance(value, str) or not value.strip():
        raise Refused(f"{what} is required")
    out = re.sub(r"\s+", " ", value).strip()
    if len(out) > limit:
        raise Refused(f"{what} is longer than {limit} characters")
    try:
        from core.security import personal_data_policy
        personal = personal_data_policy.contains_personal_health(out)
    except Exception:  # noqa: BLE001 - fail closed: unscreened text is not written
        raise Refused("the personal-content screen is unavailable: nothing is written") from None
    if personal:
        raise Refused(f"{what} carries personal content and is not written")
    return out


def evidence(items, what: str) -> list[dict]:
    """Traceable evidence only: a stored report id or a public address. A register id or a model's own conclusion is not evidence."""
    out = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict) or len(item) != 1:
            raise Refused(f"{what}: each evidence entry is one event_id or one url")
        key, value = next(iter(item.items()))
        value = str(value)
        if key == "event_id":
            try:
                out.append({"event_id": str(uuid.UUID(value))})
                continue
            except ValueError:
                pass
        elif key == "url" and re.fullmatch(r"https?://[^\s@]{4,500}", value):
            if permissions.excluded_publisher(url=value):
                raise Refused(f"{what}: evidence is from an excluded publisher")
            out.append({"url": value})
            continue
        raise Refused(f"{what}: evidence is not traceable")
    if not out:
        raise Refused(f"{what}: no traceable evidence")
    return out


def findings(items) -> list[dict]:
    out = []
    for n, item in enumerate(items if isinstance(items, list) else [], 1):
        what = f"finding {n}"
        if not isinstance(item, dict) or item.get("label") not in LABELS:
            raise Refused(f"{what}: needs one of the labels {', '.join(LABELS)}")
        kept = {"label": item["label"], "text": text(item.get("text"), f"{what} text"),
                "evidence": evidence(item.get("evidence"), what)}
        if kept["label"] == "established_fact":
            kept["verified_by"] = text(item.get("verified_by"), f"{what} verified_by", 80)
        if kept["label"] == "forecast":
            kept["resolution_criteria"] = text(item.get("resolution_criteria"), f"{what} resolution criteria")
        out.append(kept)
    return out
