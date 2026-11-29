"""Attribution for NVD-derived items (NVD API terms; CVE usage licence).

The notice appears wherever NVD-derived items are presented; text we shortened or inferred is not presented as NVD's; while reuse is
unresolved, NVD descriptions are put into no model prompt; and copies of CVE content carry MITRE's copyright designation and the CVE
usage licence, as read from cve.org (Terms of Use and page footer) on 29 November 2026.
"""

import re
from datetime import datetime, timezone

NOTICE = "This product uses the NVD API but is not endorsed or certified by the NVD."
LABEL = "CVE record retrieved via NVD"
TRUNCATED = " … [truncated]"
CVE_LICENCE = ("MITRE hereby grants you a perpetual, worldwide, non-exclusive, no-charge, royalty-free, irrevocable copyright license to "
               "reproduce, prepare derivative works of, publicly display, publicly perform, sublicense, and distribute Common "
               "Vulnerabilities and Exposures (CVE\u2122). Any copy you make for such purposes is authorized provided that you reproduce "
               "MITRE's copyright designation and this license in any such copy.")


def cve_copyright(year: int | None = None) -> str:
    return (f"Copyright \u00a9 1999-{year or datetime.now(timezone.utc).year}, The MITRE Corporation. "
            "CVE is a trademark of The MITRE Corporation.")


def cve_licence_lines(year: int | None = None) -> list[str]:
    return [NOTICE, f"{cve_copyright(year)} {CVE_LICENCE}"]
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


def with_notice(text: str, *, year: int | None = None) -> str:
    """The NVD notice and the CVE designation and licence, appended once to a presentation that mentions a CVE record or NVD."""
    if not text or NOTICE in text or not _ITEM.search(text):
        return text
    return "\n".join([text.rstrip(), "", *cve_licence_lines(year)])
