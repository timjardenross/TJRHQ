"""Attribution for NVD-derived items (NVD API terms; CVE usage licence).

Three rules: the notice appears wherever NVD-derived items are presented; text we shortened or inferred is not presented as NVD's; and,
while reuse is unresolved, NVD descriptions are put into no model prompt. The CVE licence's designation text has not been obtained from a
first-party page and is therefore not reproduced here.
"""

import re

NOTICE = "This product uses the NVD API but is not endorsed or certified by the NVD."
LABEL = "CVE record retrieved via NVD"
TRUNCATED = " … [truncated]"
_SOURCE = re.compile(r"\bnvd\b|\bnist cve\b", re.IGNORECASE)
_ITEM = re.compile(r"\bCVE-\d{4}-\d{4,}\b|\bNVD\b")


def is_nvd(source_name) -> bool:
    return bool(_SOURCE.search(str(source_name or "")))


def source_label(source_name):
    return LABEL if is_nvd(source_name) else source_name


def prompt_summary(source_name, summary):
    """What of a description may go into a model prompt."""
    return "" if is_nvd(source_name) else summary


def row_prompt_summary(row: dict) -> str:
    name = (row.get("intelligence_source_registry") or {}).get("source_name") or row.get("source_name") or row.get("source")
    return prompt_summary(name, row.get("raw_summary") or row.get("summary") or "")


def shortened(source_name, text: str, limit: int) -> str:
    """`text` cut to `limit`; for an NVD record the cut is marked, so the result is not read as NVD's wording."""
    if len(text) <= limit:
        return text
    if is_nvd(source_name):
        return text[:limit - len(TRUNCATED)].rstrip() + TRUNCATED
    return text[:limit - 3] + "..."


def with_notice(text: str) -> str:
    """The notice appended once to a presentation that mentions a CVE record or NVD. Over-inclusive by design."""
    if not text or NOTICE in text or not _ITEM.search(text):
        return text
    return f"{text.rstrip()}\n\n{NOTICE}"
