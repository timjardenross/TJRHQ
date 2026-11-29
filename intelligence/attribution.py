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


_DESIGNATION = re.compile(r"Copyright \u00a9 1999-\d{4}, The MITRE Corporation\. CVE is a trademark of The MITRE Corporation\.")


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


_NVD_HOST = re.compile(r"^https?://(?:[\w-]+\.)*nvd\.nist\.gov(?:[:/]|$)", re.IGNORECASE)
_CVE_TITLE = re.compile(r"^\s*CVE-\d{4}-\d{4,}\b", re.IGNORECASE)


def is_nvd_record(source_name, url=None, title=None) -> bool:
    """By source name or address; with no name to go by, a record titled with a CVE id is treated as one too."""
    if is_nvd(source_name) or _NVD_HOST.match(str(url or "")):
        return True
    return not source_name and bool(_CVE_TITLE.match(str(title or "")))


def event_prompt_summary(event, summary=None) -> str:
    """What of an event object's description may go into a prompt."""
    text = getattr(event, "raw_summary", None) if summary is None else summary
    nvd = is_nvd_record(getattr(event, "source_name", None), getattr(event, "canonical_url", None), getattr(event, "raw_title", None))
    return "" if nvd else (text or "")


def row_prompt_summary(row: dict) -> str:
    name = (row.get("intelligence_source_registry") or {}).get("source_name") or row.get("source_name") or row.get("source")
    if is_nvd_record(name, row.get("canonical_url") or row.get("url"), row.get("raw_title") or row.get("title")):
        return ""
    return row.get("raw_summary") or row.get("summary") or ""


def shortened(source_name, text: str, limit: int) -> str:
    """`text` cut to `limit`; for an NVD record the cut is marked, so the result is not read as NVD's wording."""
    if len(text) <= limit:
        return text
    if is_nvd(source_name):
        return text[:limit - len(TRUNCATED)].rstrip() + TRUNCATED
    return text[:limit - 3] + "..."


def with_notice(text: str, *, year: int | None = None) -> str:
    """For a presentation that mentions a CVE record or NVD: whichever of the NVD notice, the CVE designation and the CVE licence it
    does not already carry is appended, so an earlier partial footer is completed and nothing is repeated."""
    if not text or not _ITEM.search(text):
        return text
    designation = "" if _DESIGNATION.search(text) else cve_copyright(year)
    licence = "" if CVE_LICENCE in text else CVE_LICENCE
    missing = [line for line in ("" if NOTICE in text else NOTICE, f"{designation} {licence}".strip()) if line]
    return "\n".join([text.rstrip(), "", *missing]) if missing else text
