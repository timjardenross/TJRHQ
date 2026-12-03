# Extended Programme: Final Report (December 2026)

Status: final for this programme. Dates are UTC unless marked AEDT. Maturity labels follow the revised definitions in `INTEL-EXTENDED-PROGRAMME-REPORT-2026-12.md` R.1: Discovered, Validated, Intelligence demonstrated, Intelligence advantage demonstrated. **No item in this programme reached "intelligence demonstrated" or "advantage demonstrated".**

Companion documents: `INTEL-EXTENDED-PROGRAMME-REPORT-2026-12.md` (revisions 1–4, sections A–R.12) and `INTEL-DISCOVERY-REGISTER-2026-12.md` (sections 13–15).

## 1. Constraints held throughout

- No production changes, platform code, production source configuration or scheduled jobs.
- No publisher contact, no PDB interruption, no access-control circumvention.
- No accounts, tokens or paid commitments created. The UCDP and Cloudflare Radar tokens were **not** created; both remain Captain decisions.
- ACLED consent was not sought. Its licence limits are recorded (no dashboards serving raw rows; no LLM or ML use without written consent).
- Environment network changes: four primary hosts added earlier (www.federalregister.gov, ofac.treasury.gov, portwatch.imf.org, www.mofcom.gov.cn). `ucdp.uu.se` added on 3 December after the Captain's go-ahead, through the approval prompt.
- The Guardian remains excluded.

## 2. What was done

| Workstream | Output | Maturity |
|---|---|---|
| Reference-set replay, H1–H6 (v3 set) | R.2. Results inconclusive or not testable for most hypotheses (data limits) | Discovered |
| H3 on stored per-event dispositions | R.8.1. 18 scored records. WATCH 9 of 12 hits vs BRIEF 1 of 3; ESCALATE 1 of 1; REFERENCE 1 of 1; SUPPRESS 0 of 1. The inversion pattern H3 tests for appears. Sample too small. No thresholds tuned | Discovered |
| Live feed sample (12 validated feeds) | R.3 (one snapshot) plus sustained collection (section 4) | Validated (structure) |
| Historical cases and corrections | R.4 and register section 14. Earlier claims corrected (section 3) | Validated (corrected) |
| Corporate and historical comparisons | R.9. SA storm and blackout warnings; four corporate distress cases | Validated (dated facts); Discovered (rules) |
| Primary verification of 2026 transmission claims | R.10. BIS rule confirmed; OFAC actions confirmed; MOFCOM "No. 70" unresolved; PortWatch data not obtained | Validated / Discovered |
| Conflict sources without ACLED | R.8.2. GDELT, UCDP, ReliefWeb, CrisisWatch assessed; Radar value assessed | Discovered to Validated (licences) |
| UCDP GED scoping | R.11 and R.12. Licence CC BY 4.0 confirmed on primary page; GED v26.1 scoped (417,968 events, 1989–2025, 126 countries) | Validated (dataset structure) |
| Developmental intelligence examples | R.8.3. Five examples from OpenAlex | Validated (abstract read) |
| Sustained collection | Section 4 | Discovered (short sample) |
| Sample digest | Section 6 | Validated items only |

## 3. Corrections made during the programme

These are recorded so earlier statements are not repeated.

- SA blackout lightning cause: AEMO says lightning-caused faults were unlikely. The 80,000-strike figure is unverified.
- Heathrow 2025: the airline warning was private (15 March); it became public on 2 April.
- Carillion: first public warning 10 July 2017, not 2016.
- Dick Smith: the supplier concern found is post-event only. The "$70.5m drawn" figure is unresolved (R.4 against R.9) and is not to be quoted.
- China rare-earth suspension: reported extended to 10 January 2027, but this is unverified; MOFCOM "Announcement No. 70" is not confirmed (R.10).
- OFAC 28 April 2026: no Turkish bank is listed (earlier claim refuted).
- BIS rule date: published and effective 19 November 2026; "16 November" is most likely the public-inspection date.
- Slater & Gordon: the agent classed it as a false alarm, but a going-concern conclusion reported for February 2018 would fall inside a two-year window. That date is not confirmed (section 9). **Unresolved.**

## 4. Sustained collection: what happened

The planned experiment was twelve feeds polled six times, twenty minutes apart, with conditional GET and a first-seen record. It did not run as designed.

- The background collector stopped three times. Each stop followed one pass. The sandbox appears to have suspended, which killed detached processes.
- Pass 1 ran at 09:51 UTC. A restart produced a pass at 10:21 UTC that **overwrote the snapshot folder** for its pass number, so the 10:21 data is lost. The fetch log retains both passes' rows.
- One scheduled pass (p4 at 08:08 AEDT) was missed and run late at 08:38 AEDT. It is noted here, not hidden.
- Passes were then run as foreground commands, one per stage, with separate folders:

| Pass | Time (AEDT) | Feeds with new content | Items seen | New vs earlier passes |
|---|---|---|---|---|
| p3 | 07:48 | 8 | 175 | 175 (baseline) |
| p4 | 08:38 | 8 | 165 | 8 |
| p5 | 08:44 | 7 | 165 | 2 |
| p6 | 08:58 | 7 | 165 | 0 |

Observations: conditional GET worked (about a third of responses were 304 on each pass). Most feeds returned no new items after the first pass. Passes p5 and p6 were close together, so a latency measure is not possible from this sample. Items were matched by GUID, link or title, and a changed item with the same identifier would be counted as a repeat.

**What this does not show:** the twenty-minute cadence, latency to publication, or a multi-hour pattern. The experiment's stated measures (new, duplicate, distinct developments, relevance, latency, request volume) are only partly met: new versus duplicate and request volume are measured; relevance and latency are not.

## 5. Failures and limits

- Crossref: HTTP 429 on every request from this environment (public-pool behaviour). A fix needs a contact address, which was deferred.
- arXiv: unreachable at the time of an earlier probe.
- GDELT DOC API: throttled (429). Raw files reachable.
- ReliefWeb: requires an approved appname.
- UCDP API: requires a token. Bulk download via the downloads page works.
- PortWatch data: on an ArcGIS host that is not allowlisted. Monthly Hormuz counts for January–June 2026 were **not obtained**.
- Federal Register full text: redirects to unblock.federalregister.gov, which is refused (403).
- Cloudflare Radar: unauthenticated probe returns error 9106. Developer documentation host did not resolve. Licence conflict between English (CC BY-NC 4.0) and French (CC BY 4.0) About pages is unresolved.
- MCP connectors: several failed through the proxy and were not used.
- Merge-gate: several failures on PR #891 were from runs superseded by later pushes (cancelled jobs count as failures). The final run for 55076357 passed in full, including merge-gate.

## 6. Sample intelligence digest

Limited to items with primary or dated evidence. Nothing here has been tested against outcomes.

1. **BIS remote-access interim rule (Validated, primary abstract).** Published and effective 19 November 2026. Requires licences for remote compute access by overseas data centres for companies headquartered in D:5 or Macau, adds due diligence, and rescinds the AI Diffusion Rule. Australia is not among the five named countries; full text was not retrieved, so exposure for Australian tenants is unverified.
2. **OFAC Iran-related actions, April and July 2026 (Validated, primary).** Shadow-fleet designations on 24 April, a shadow-banking action on 28 April (no Turkish bank listed), and the Shamkhani network on 14 July with about twenty vessels. No Australian entity found.
3. **MOFCOM rare-earth controls (Discovered, unresolved).** Only a spokesperson reply on 26 November about continuing the Kuala Lumpur consultation arrangement. The announcement number and dates are not confirmed. Any decision should wait for the primary text.
4. **SA storm warnings and the 2016 blackout (Validated, AEMO final report).** No specific electricity-system warning preceded the failure; only the storm warning did. A warning-only rule based on damaging-wind warnings would have flagged about 617 SA days since 2006, so its precision is very low. The lesson is operational, not a public-alert rule.
5. **UCDP GED v26.1 (Validated, dataset structure).** Free, CC BY 4.0, with citation. 417,968 events, 1989–2025, 126 countries. Coverage ends in 2025, so it cannot inform the 2026 periods. Row counts rise after 2021, which may partly reflect coverage growth.
6. **Developmental examples (Validated, abstract read).** Distress-versus-default contagion in bank networks; scenario neutrality in Robust Decision Making; insurance pricing for resilient power networks; safety culture in Spanish nuclear plants; anticipatory governance. Each rests on a single abstract read.

## 7. Decisions still open for the Captain

1. Allowlist the ArcGIS host for PortWatch CSV downloads? (Persistent network change; not made.)
2. Allowlist the Federal Register full-text host? (Refused today; needed for full BIS text.)
3. Approve a Cloudflare Radar token or a UCDP token? (Neither created; an account is needed first.)
4. Restart a sustained collection run? A multi-hour run needs the sandbox not to suspend, which the environment has not supported so far.
5. Resolve the Slater & Gordon classification and the MOFCOM announcement number from primary sources, if wanted.

## 8. Recommended next steps

- Use GDELT raw files as the cheapest next conflict-source test, since they need no account.
- Hold any transmission rule until the MOFCOM text and PortWatch series are obtained.
- Treat the H3 inversion as a hypothesis to test on a larger scored set, not as a basis for changing thresholds.
- Keep PR #891 as a draft until the Captain has reviewed sections R.4 and 14 of the register.

## 9. Review of corrections, 4 December 2026

This was a review by an AI subagent. It was not a human review or a Codex review.

**Document consistency.** The corrections in report R.4, R.9 and R.10, register section 14 and section 3 above were compared with each other and with earlier text. Stale statements in report A.7, A.8, F.1, F.4, L, O and R.5 and register section 13 were marked or fixed. "Demonstrated" wording in R.2, R.4, R.5 and R.6 was lowered to match this report.

**Primary re-read (4 December 2026).**

| Claim | Source read | Result |
|---|---|---|
| SA blackout lightning and Black System time | AEMO final report (aemo.com.au) | Confirmed: lightning unlikely to have caused the faults; 16:18. No "80,000" figure found in its text |
| SA warning times and 617 days | Same report | Thunderstorm warnings at 10:40, 12:57, 14:40 and 15:54 precede the event; 17:52 follows it. The 617 days are damaging-wind warnings only. R.9 corrected |
| Carillion 2017 warning dates | National Audit Office report on Carillion (June 2018) | Confirmed: first 2017 profit warning 10 July; further warning with half-year results 29 September |
| OFAC 28 April 2026 | ofac.treasury.gov recent-actions page | Confirmed: no Turkish bank listed; the Turkey link found is one individual |
| BIS rule | federalregister.gov API record 2026-23529 | Confirmed: interim final rule, published and effective 19 November 2026, 91 FR 74970 |

**Not re-checked or still unresolved.**

- Heathrow 15 March and 2 April 2025 dates: parliament.uk hosts answered with a bot challenge (403), so the check stopped. Consistent across documents only.
- Carillion figures sourced to parliamentary and Commons Library material (£63m, £761m, the FCA finding): not re-checked, for the same reason.
- Dick Smith: no ASX document was fetched (ASX terms restrict automated copying). Net debt, facility, supplier-reporting timing and the update dates are not re-checked. The $70.5m drawn figure and whether the October and November 2015 updates count as pre-event signals are unresolved.
- Slater & Gordon: the February 2018 going-concern conclusion was not confirmed. A secondary report read (Legal Futures, 27 February 2017) shows a going-concern statement a year earlier. Classification unresolved.
- MOFCOM announcement number, measures and 10 January 2027 date; the "16 November" public-inspection inference: not re-checked.
- AER 13-day market suspension: not re-checked.
- Other open items are unchanged and were outside this review, including the Optus timeline, PortWatch cadence and counts, OpenAlex and Semantic Scholar limits, the SWIFT effective date, the Eyre Peninsula storm date and the Cloudflare Radar licence.
