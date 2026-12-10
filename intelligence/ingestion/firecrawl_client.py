"""
Shared Firecrawl fetch-path capability.

Genuinely reusable, last-resort fetch layer for sources whose plain
urllib.request fetch a) doesn't just get a UA-based bot block that a
different header would fix, but b) hits a real Cloudflare/Azure Front Door
JS-challenge or WAF block — confirmed live from THIS production host
(not a sandbox artifact) for Downdetector Australia, AEMO Market Notices,
and Fastly Status (see
.claude/skills/bot-reviews/fixes-2026-08-09/firecrawl-production-provisioning.md
for the full write-up and the real cost math).

Calls Firecrawl's REST API directly (POST https://api.firecrawl.dev/v2/scrape)
with FIRECRAWL_API_KEY — NOT the interactive `firecrawl` CLI, which is
session-local tooling with no place in an unattended production cron path.

── Cost discipline (read before adding a new caller) ───────────────────────
FIRECRAWL_API_KEY is the Captain's own personal Firecrawl account. Free plan:
1,000 scrapes/month HARD CAP shared across ALL usage on that account (this
pipeline + any ad hoc interactive use), 2 concurrent requests max. Every call
into this module spends one real credit — there is no free retry.

  1. This module enforces the 2-concurrent-request account limit itself via
     a process-wide semaphore, regardless of how many adapter threads
     (collection_engine.py's ThreadPoolExecutor, max_workers=8) call it at
     once. Callers do not need to (and should not try to) manage
     concurrency themselves.
  2. Cadence/source-count discipline (which sources, how often) still lives
     in intelligence/scheduler.py and each adapter's own allowlist — this
     module does not decide who's allowed to call it. But it DOES enforce a
     real hard cap regardless of what that discipline does or doesn't
     prevent: every call to `scrape()` below is gated by
     intelligence/ingestion/external_fetch_budget.py's atomic,
     DB-backed check-and-increment against a safe ceiling (850/1,000 —
     85% of the real Free-plan cap, see that module's docstring for the
     full design and the cycle-rollover handling). A call past the ceiling
     raises instead of firing — a cron misconfiguration, a retry-loop bug,
     or a new caller added without doing this math can no longer silently
     blow through the account's monthly quota.
  3. Adapters should call this ONLY as a fallback after a plain fetch has
     already failed with a genuine blocking signal (e.g. HTTP 403) — never
     as the first attempt — so a source that stops being blocked stops
     costing credits automatically, with no code change required.
"""

import json
import logging
import os
import threading
import time
import urllib.error
import urllib.request

from intelligence.config import (
    FIRECRAWL_API_KEY,
    FIRECRAWL_API_KEY_2,
    HTTP_TIMEOUT_SECONDS,
)
from intelligence.ingestion import external_fetch_budget, firecrawl_accounting

log = logging.getLogger(__name__)

_SCRAPE_ENDPOINT = "https://api.firecrawl.dev/v2/scrape"   # v1 returns HTTP 410 from 2026-12-10 15:00 UTC; migrated 10 Dec 2026
# v2 serves a cached copy younger than maxAge (default 2 days). Listing pages here must be current, so default to no cache; override only deliberately.
_MAX_AGE_MS = max(0, int(os.environ.get("FIRECRAWL_MAX_AGE_MS", "0") or 0))
_UA = "USS-TJR-Intelligence-Agent/1.0"

# Firecrawl Free plan hard limit: 2 concurrent requests, PER ACCOUNT.
# Process-wide (module-level singleton) semaphores, one per account, so
# each account's own concurrency cap is enforced independently regardless
# of how many adapter threads call this module — a second account adds a
# second independent 2-request allowance, not a shared one.
_CONCURRENCY_LIMIT = 2
_semaphores = {
    "firecrawl": threading.Semaphore(_CONCURRENCY_LIMIT),
    "firecrawl_2": threading.Semaphore(_CONCURRENCY_LIMIT),
}


# Firecrawl's per-minute rate limit (the 429 "Rate limit exceeded ... req/min"
# error seen on the 06:00 sweep, when ~12 Firecrawl-path sources fire in a
# burst) is independent of the concurrency cap above. Space calls per account
# so a burst can never exceed ~8 req/min, and retry once on a 429, honouring
# the API's own retry_after_seconds.
_MIN_CALL_GAP_SECONDS = 7.5
_MAX_429_WAIT_SECONDS = 60
_spacing_lock = threading.Lock()
_last_call_at = {"firecrawl": 0.0, "firecrawl_2": 0.0}


def _wait_for_spacing(provider: str) -> None:
    """Block until at least _MIN_CALL_GAP_SECONDS after this account's last call."""
    with _spacing_lock:
        wait = _last_call_at[provider] + _MIN_CALL_GAP_SECONDS - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _last_call_at[provider] = time.monotonic()


def _retry_after_seconds(detail: str) -> float:
    try:
        return float(json.loads(detail).get("retry_after_seconds"))
    except (ValueError, TypeError, AttributeError):
        return _MIN_CALL_GAP_SECONDS * 2


class FirecrawlNotConfigured(RuntimeError):
    """Raised when neither Firecrawl account is configured — fails loud,
    never silently skips."""


def _acquire_fixed(provider: str) -> tuple[str, str]:
    """PDB_P3_FIRECRAWL_NO_FAILOVER: the named account or a refusal. Never another account; nothing is sent or counted once the
    account is known to be exhausted for its billing cycle."""
    keys = {"firecrawl": FIRECRAWL_API_KEY, "firecrawl_2": FIRECRAWL_API_KEY_2}
    if provider not in keys:
        raise ValueError(f"Unknown Firecrawl account: {provider!r}")
    if not keys[provider]:
        raise FirecrawlNotConfigured(f"no key configured for the {provider} account - no other account is used")
    if firecrawl_accounting.is_exhausted(provider):
        raise external_fetch_budget.FetchBudgetExceeded(
            f"{provider} is exhausted for this billing cycle - refused without a call, retry or account switch")
    external_fetch_budget.check_and_increment(provider)
    return keys[provider], provider


def _acquire_account(account: str | None = None) -> tuple[str, str]:
    """Picks which Firecrawl account this call spends against: the primary
    account (FIRECRAWL_API_KEY) normally, automatically failing over to the
    second account (FIRECRAWL_API_KEY_2) once the primary's safe ceiling has
    been reached for the current billing cycle — the two accounts are
    billed and capped independently, so key 1 running out no longer stops
    every Firecrawl-dependent source for the rest of that cycle.

    Only a confirmed ceiling breach (FetchBudgetExceeded) triggers failover.
    A FetchBudgetCheckFailed (the check itself couldn't be completed — e.g.
    Supabase unreachable) is deliberately NOT treated as a failover
    trigger and is left to propagate: that's an ambiguous state, not a
    confirmed "key 1 is out", and this module's fail-safe design (see
    external_fetch_budget.py) means an unverifiable check must still
    refuse rather than cycle through credentials looking for one that
    happens to work.

    With PDB_P3_FIRECRAWL_NO_FAILOVER set there is no failover: ``account``
    (default the primary) is used or the call is refused.

    Returns (api_key, provider_name)."""
    if firecrawl_accounting.no_failover():
        return _acquire_fixed(account or "firecrawl")
    if FIRECRAWL_API_KEY:
        try:
            external_fetch_budget.check_and_increment("firecrawl")
            return FIRECRAWL_API_KEY, "firecrawl"
        except external_fetch_budget.FetchBudgetExceeded:
            if not FIRECRAWL_API_KEY_2:
                raise
            log.warning(
                "[firecrawl] primary account at its safe ceiling for this "
                "billing cycle — failing over to the second Firecrawl account"
            )
    elif not FIRECRAWL_API_KEY_2:
        raise FirecrawlNotConfigured(
            "FIRECRAWL_API_KEY not set — cannot use the Firecrawl fetch path "
            "(see .claude/skills/bot-reviews/fixes-2026-08-09/"
            "firecrawl-production-provisioning.md)"
        )

    external_fetch_budget.check_and_increment("firecrawl_2")
    return FIRECRAWL_API_KEY_2, "firecrawl_2"

# A rendered-page fetch legitimately takes longer than a plain HTTP GET —
# give it real headroom rather than reusing the tight plain-fetch timeout.
_DEFAULT_TIMEOUT = HTTP_TIMEOUT_SECONDS * 3


def scrape(url: str, formats: list[str] | None = None, timeout: int | None = None, account: str | None = None) -> dict:
    """
    Fetch `url` through Firecrawl's real /v2/scrape REST endpoint (a genuine
    headless-browser render — bypasses the plain-HTTP JS-challenge/bot-
    detection blocks the calling adapter already hit). Returns the API's
    `data` dict (keys depend on `formats`, e.g. markdown/rawHtml/metadata).

    Raises RuntimeError (or FirecrawlNotConfigured) on any failure — never
    returns partial or fabricated content. Also raises
    external_fetch_budget.FetchBudgetExceeded /
    external_fetch_budget.FetchBudgetCheckFailed (both RuntimeError
    subclasses) if both accounts' monthly hard-cap circuit breakers refuse
    this call — see external_fetch_budget.py, this module's own docstring
    point 2, and _acquire_account()'s failover behaviour above.

    ``account`` ("firecrawl" or "firecrawl_2") only has effect with
    PDB_P3_FIRECRAWL_NO_FAILOVER set.
    """
    if not FIRECRAWL_API_KEY and not FIRECRAWL_API_KEY_2:
        raise FirecrawlNotConfigured(
            "FIRECRAWL_API_KEY not set — cannot use the Firecrawl fetch path "
            "(see .claude/skills/bot-reviews/fixes-2026-08-09/"
            "firecrawl-production-provisioning.md)"
        )

    # Hard-cap circuit breaker(s): gate BEFORE the real outbound call, and
    # count this attempt regardless of whether it goes on to succeed or
    # fail below (see external_fetch_budget.py's billing-verification
    # notes). Deliberately NOT caught here — a refusal (from both accounts)
    # must propagate to the caller so it degrades gracefully at the
    # adapter/collection-engine layer instead of silently being swallowed.
    api_key, provider = _acquire_account(account)

    formats = formats or ["markdown", "rawHtml"]
    payload = json.dumps({"url": url, "formats": formats, "maxAge": _MAX_AGE_MS}).encode("utf-8")
    req = urllib.request.Request(
        _SCRAPE_ENDPOINT,
        data=payload,
        method="POST",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": _UA,
        },
    )

    with _semaphores[provider]:
        for attempt in (1, 2):
            _wait_for_spacing(provider)
            try:
                with urllib.request.urlopen(req, timeout=timeout or _DEFAULT_TIMEOUT) as resp:  # nosec B310 - request url is the fixed _SCRAPE_ENDPOINT constant (api.firecrawl.dev); target `url` travels only inside the JSON payload, not as the fetch scheme - reviewed 2026-09-12
                    body = json.loads(resp.read().decode("utf-8", errors="replace"))
                break
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", errors="replace")[:500]
                if exc.code == 402 and firecrawl_accounting.no_failover():
                    firecrawl_accounting.mark_exhausted(provider)
                    firecrawl_accounting.record_call(provider, "scrape", attempt, 0, "estimated", False)
                    raise external_fetch_budget.FetchBudgetExceeded(
                        f"{provider} is exhausted (HTTP 402 payment required) for {url} - no retry, no account switch") from exc
                if exc.code == 429 and attempt == 1:
                    wait = min(_retry_after_seconds(detail) + 1, _MAX_429_WAIT_SECONDS)
                    log.warning("[firecrawl] 429 for %s - retrying once after %.0fs", url, wait)
                    time.sleep(wait)
                    continue
                firecrawl_accounting.record_call(provider, "scrape", attempt, 0 if exc.code in (402, 429) else 1, "estimated", False)
                raise RuntimeError(f"Firecrawl scrape HTTP {exc.code} for {url}: {detail}") from exc
            except Exception as exc:
                firecrawl_accounting.record_call(provider, "scrape", attempt, 1, "estimated", False)
                raise RuntimeError(f"Firecrawl scrape request failed for {url}: {exc}") from exc

    reported = firecrawl_accounting.reported_credits(body)
    firecrawl_accounting.record_call(provider, "scrape", attempt, 1 if reported is None else reported,
                                     "estimated" if reported is None else "reported", bool(body.get("success")))

    if not body.get("success"):
        raise RuntimeError(f"Firecrawl scrape unsuccessful for {url}: {body.get('error', body)}")

    data = body.get("data") or {}
    upstream_status = (data.get("metadata") or {}).get("statusCode")
    if upstream_status and upstream_status >= 400:
        raise RuntimeError(
            f"Firecrawl reached {url} but the upstream page itself returned "
            f"HTTP {upstream_status}"
        )

    log.info("Firecrawl scrape ok via %s: %s (upstream status %s)", provider, url, upstream_status)
    return data


def fetch_html(url: str, timeout: int | None = None) -> str:
    """Convenience wrapper for adapters that want raw HTML (Downdetector's
    regex parser, ScrapeAdapter's BeautifulSoup extraction)."""
    data = scrape(url, formats=["rawHtml"], timeout=timeout)
    html = data.get("rawHtml")
    if not html:
        raise RuntimeError(f"Firecrawl returned no rawHtml for {url}")
    return html


def fetch_markdown(url: str, timeout: int | None = None) -> str:
    """Convenience wrapper for adapters that want cleaned markdown text."""
    data = scrape(url, formats=["markdown"], timeout=timeout)
    md = data.get("markdown")
    if not md:
        raise RuntimeError(f"Firecrawl returned no markdown for {url}")
    return md
