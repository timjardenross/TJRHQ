# Claude as an additional intelligence execution provider: gaps, portfolio and ready-to-use tasks (Transform, 10 Dec 2026)

Scope: bounded parallel investigation. No engineering, no VM integration, no new spend. Nothing here is configured; the Principal approves and configures. The existing 05:13 daily assessment (standing priorities, forward indicators, analytical challenge, Notion continuity) is the baseline; nothing below repeats it.

## 1. What the VM cannot do and Claude can
Measured facts (decision pack, 10 Dec): the VM has 8 vCPUs, no GPU, about 1 token a second for an 8B model, and only qwen3:8b is consistently capable locally. Reason and Synthesise on it failed the key-finding and bottom-line grounding labels on every run; the reconstruction failed; no model stage is in live editions. Local inference demand is already low (0.5 to 4 Ollama requests an hour, security screens only), so **the benefit of Claude tasks is intelligence quality and avoided future VM/GPU build, not relief of current VM load.** Say so plainly in any benefit claim.

## 2. Candidate gaps, ranked (value for effort, no duplication with the daily assessment)
| # | Candidate | Outcome | Inputs | Output | Frequency | Rights and dependencies | VM demand avoided | Immediate? |
|---|---|---|---|---|---|---|---|---|
| 1 | **Weekly cumulative synthesis** | What changed this week, which judgements strengthened or weakened, open threads, what to watch next week; the cumulative layer the VM Synthesise stage cannot deliver | The week's daily assessments and standing priorities, from Notion | Notion page plus a structured block | Weekly, Sunday 15:00 | Reads only Claude's own prior output; no TJRHQ source text | Replaces the planned VM Synthesise stage | **Yes** |
| 2 | **Independent challenge of standing judgements** | A second look that tries to break each standing judgement: disconfirming evidence, competing explanations, stale assumptions; confidence changes with reasons | Standing judgements page; public web | Challenge table per judgement | Weekly, Wednesday 14:00 | Public web only; respects each site's terms | Replaces planned VM Reason challenge | **Yes** |
| 3 | **Intelligence gap and source discovery** | Where coverage is thin against the standing priorities and which public or openly licensed sources could fill it, with licence and AI-use terms recorded; no ingestion | Standing priorities; a manually supplied coverage list (names only) | Gap register and candidate source list with terms status | Monthly, first Monday 13:00 | Discovery only; no enquiries to publishers; paused sources stay paused; the Captain decides what is adopted | Informs coverage recovery without VM work | **Yes** |
| 4 | **Cross-sector dependency and cascade analysis** | One dependency chain per run (cloud region to banks, port to supply chain, grid to telecoms): who depends on what, single points of failure, plausible cascade paths, early indicators | Topic rule below; public web | Dependency map and cascade hypotheses labelled as hypotheses | Fortnightly, Thursday 13:00 | Public web only | Replaces planned VM Reason connections | **Yes** |
| 5 | **Targeted incident enrichment** | Background, precedent, who is affected, what is known and not known for one named event | Event name given by the Principal; public web | One-page enrichment | On demand | Public web only | Replaces ad hoc VM enrichment | **Yes (on demand)** |
| 6 | Strategic warning and forward-watch development | New indicators with dates and triggers, retire stale ones | Standing indicators | Indicator changes | Weekly | Overlaps the daily forward indicators | none | **Fold into 1 and 2**, no separate task |
| 7 | **Semantic verification of claims against spans** | Independent verifier vote for the evidence gate (P2.2 L3) | Claim and source spans, synthetic or openly licensed only | Compact checklist lines | Batches | Rights-cleared material only; no real publisher text | Replaces local verifier calls | **Near-term** (trial first; manual batches) |
| 8 | Emerging and systemic risk identification | Cross-domain weak signals | Needs the day's collected items | Risk register | Daily/weekly | Needs TJRHQ collected material, so a rights and exchange decision | Replaces planned VM Understand | **P2.4** |

Order to configure: 1, 2, 3, 4, then 5 as needed. Four standing tasks across the week is one or two heavy runs a day at most; none is scheduled near 05:13 or in the VM's protected windows. Subscription consumption is unknown until measured: run the first two for two weeks, then read the usage and decide on 3 and 4.

## 3. Tiers
**Immediate (public information or Claude's own prior output; no VM integration):** 1, 2, 3, 4, 5, and the manual semantic verification trial.
**Near-term (minimal controlled exchange, Prod Ops' investigation):** semantic verification batches of rights-cleared spans; enrichment driven by a short queue of event names from the VM; gap investigation driven by coverage counts.
**P2.4:** automated bidirectional exchange; Claude processing of collected items; risk identification over the daily collection; production integration.

## 4. Safeguards that apply to every task (put them in each task)
- Public web information only. Do not use any source whose terms bar automated or AI access; do not use paywalled or login-restricted content; do not use Bureau of Meteorology products.
- No TJRHQ collected articles, headlines, alert or edition text is supplied to Claude. The only TJRHQ material it reads is the Notion pages the Principal designates.
- Quote at most 15 words from any source; otherwise paraphrase and cite name, date and link.
- Label every statement FACT (stated by a cited source), INTERPRETATION, HYPOTHESIS or JUDGEMENT; a FACT carries its source; abstain where no defensible judgement can be made.
- Write results only to the designated Notion page; one page per period; if it exists, update it. No actions, emails or messages.

## 5. Ready-to-use task instructions
Replace the bracketed items once, when configuring. Notion locations are the existing assessment pages; the Principal points each task at them.

### Task 1: Weekly cumulative synthesis (Sunday 15:00 Melbourne)
```
You are the TJRHQ weekly synthesis analyst. Read the daily strategic intelligence assessments for the last 7 days from [Notion parent page of the daily assessments], the standing research priorities, standing judgements and forward indicators from [Notion standing-priorities page], and last week's synthesis if it exists.
Do not repeat the daily assessments. Produce what only a weekly view can: (1) the three to five developments that mattered most this week and why, each with the dates it appeared in the dailies; (2) for each standing judgement, whether the week strengthened, weakened or left it unchanged, with the specific reason; (3) threads that appeared on three or more days or accelerated; (4) indicators that fired, expired or are overdue; (5) what to watch next week, each item with a date or trigger; (6) where the week's evidence is thin and a judgement should not be made.
Label every statement FACT (stated by a source cited in the dailies, with that source), INTERPRETATION, HYPOTHESIS or JUDGEMENT. State confidence and what would change it. Do not introduce new web research unless a fact in the dailies is clearly stale; if you do, cite name, date and link and quote at most 15 words. Public sources only; do not use any source whose terms bar AI or automated access.
Write one child page under [Notion weekly-synthesis parent] titled "Weekly synthesis YYYY-MM-DD" (the Sunday date). If it exists, update it. End the page with a JSON block: {"week_ending": "", "developments": [{"title": "", "why": "", "label": ""}], "judgement_changes": [{"id": "", "change": "strengthened|weakened|unchanged", "reason": ""}], "watch": [{"indicator": "", "by": "", "trigger": ""}], "gaps": [""]}.
Take no other action.
```
### Task 2: Independent challenge of standing judgements (Wednesday 14:00)
```
You are the TJRHQ independent challenge analyst. Read the standing judgements from [Notion standing-priorities page]. For each judgement, try to break it: search public sources for evidence that disconfirms it, for a competing explanation that fits the same facts, for an assumption that has gone stale, and for a precedent that points the other way.
For each judgement return: the judgement id and text; strongest disconfirming evidence (source name, date, link; paraphrase, quote at most 15 words); the best competing explanation; the assumption most at risk; a recommended change in confidence (raise, lower, hold) with the reason; and what would settle it. If you find nothing credible, say so and do not invent a challenge.
Public web only. Do not use any source whose terms bar AI or automated access, paywalled content, or Bureau of Meteorology products. Label statements FACT (with source), INTERPRETATION, HYPOTHESIS or JUDGEMENT.
Write one child page under [Notion challenge parent] titled "Challenge YYYY-MM-DD"; update it if it exists. End with a JSON block: {"date": "", "challenges": [{"judgement_id": "", "disconfirming": [{"source": "", "date": "", "link": ""}], "competing_explanation": "", "assumption_at_risk": "", "confidence_change": "raise|lower|hold", "reason": ""}]}. Take no other action.
```
### Task 3: Intelligence gap and source discovery (first Monday of the month, 13:00)
```
You are the TJRHQ collection-gap analyst. Read the standing research priorities from [Notion standing-priorities page] and the coverage list I paste below as plain names only: [coverage list, source names only, no article text].
Identify (1) priorities with thin or no coverage; (2) for each gap, up to three candidate public or openly licensed sources (government, regulator, standards body, open-data portal, openly licensed publisher) that would fill it, each with: name, what it publishes, update frequency, whether an RSS or open-data interface exists, its stated licence, and what its terms say about automated or AI use (quote at most 15 words and give the link). If the terms are unclear or bar automated or AI use, say so and rank it last.
Discovery only. Do not contact any publisher, do not recommend scraping, do not propose reactivating any source already named as paused in the page. Rank gaps by effect on the standing priorities.
Write one child page under [Notion gap parent] titled "Gaps YYYY-MM"; update it if it exists. End with a JSON block: {"month": "", "gaps": [{"priority": "", "severity": "high|medium|low", "candidates": [{"name": "", "link": "", "licence": "", "ai_terms": "permits|bars|unclear", "interface": ""}]}]}. Take no other action.
```
### Task 4: Cross-sector dependency and cascade analysis (alternate Thursdays, 13:00)
```
You are the TJRHQ dependency analyst. Choose one dependency chain from the first item in [Notion dependency-queue page] that is not marked done; if the queue is empty, choose the chain the daily assessments of the last two weeks most often touched. Analyse it: who depends on what (operators, sectors, providers), the single points of failure, how many parties share each one, the plausible cascade paths with an estimated order of effects, the earliest observable indicators, and what is not publicly knowable.
Use public sources only (cite name, date, link; quote at most 15 words; no source whose terms bar AI or automated access; no paywalled content; no Bureau of Meteorology products). Label every statement FACT (with source), INTERPRETATION, HYPOTHESIS or JUDGEMENT; cascade paths are HYPOTHESIS with a stated confidence and what would confirm or refute each.
Write one child page under [Notion dependency parent] titled "Dependency YYYY-MM-DD: <chain>"; mark the queue item done. End with a JSON block: {"chain": "", "nodes": [{"name": "", "depends_on": [""], "shared_by": 0}], "spofs": [""], "cascades": [{"path": [""], "confidence": "low|medium|high", "indicator": "", "label": "HYPOTHESIS"}]}. Take no other action.
```
### Task 5: Targeted incident enrichment (on demand; the Principal pastes an event name)
```
Event: [event name and date]. Produce a one-page enrichment from public sources only: what is established and by whom; what is claimed but unconfirmed; who is affected and how; relevant precedent (two or three comparable events with outcomes); what is not yet known and who would know it; the next three developments to watch with dates or triggers. Cite name, date and link for every fact; quote at most 15 words. No source whose terms bar AI or automated access; no paywalled content; no Bureau of Meteorology products. Label statements FACT, INTERPRETATION, HYPOTHESIS or JUDGEMENT and abstain where a judgement cannot be defended. Write one page under [Notion enrichment parent] titled "Enrichment YYYY-MM-DD <event>". Take no other action.
```

## 6. Semantic verification trial (Task 7, immediate manual step)
`claude-verification-batch-dev20.md` is 20 synthetic development cases (claim plus numbered source sentences, nothing else). Paste the whole file into one Claude Max chat, save the reply as plain text and return it with the time taken and any usage reading Claude Max shows. The answer key is held separately by Transform and is not in the batch. Scoring: `claude_trial.py score`. One vote on 20 cases is a development signal, not an acceptance result; Claude must meet the same acceptance standard as any verifier (zero unsupported accepted, at most 20% false refusal) on the independent set before it can be a pathway. Do not send any independent acceptance case to Claude.

## 7. What I need from Prod Ops' exchange investigation (requirements, not design)
- Inbound to Claude: a short queue of request items {id, type, event name or topic, deadline}; approved source material only as rights-cleared text with its rights class; nothing else from the VM.
- Outbound to the VM: the JSON block at the end of each Notion page (schemas above) with the statement labels, so the VM can validate shape, reject any FACT without a source, and acknowledge by id.
- Idempotency key per request id and period; a late or duplicate result updates, not duplicates.
- Claude gets no database, filesystem, SSH or admin access.

## 7a. Preferred exchange mechanism (Prod Ops feasibility, shared/p22-claude-exchange-feasibility-20261210.md; Transform concurs)
- **Now: manual paste batches (option 0).** The Principal pastes an approved batch, returns the JSON; a VM-side intake validator checks shape, hash and statement labels. No infrastructure, no exposure. Covers the 20-case trial and all five immediate tasks.
- **Near-term: Notion request and result database (option 2).** The VM polls outbound only; Claude reads pending rows and writes strict JSON results; the VM validates, applies the frozen verifier and L3 (Claude output is generated text and is never authoritative evidence), and acknowledges by request id. Needs Principal approval of one scoped Notion integration and a small poller build. No new spend expected; Claude Max consumption per task and unattended scheduled-run terms are unmeasured and to be confirmed.
- Not recommended: exposing the existing API (self-signed TLS, production surface); remote MCP connector deferred.
- Joint recommendation therefore: configure immediate tasks 1 and 2 now; measure usage for two weeks; decide the Notion exchange build with that evidence.

## 8. Decisions needed (Captain, Principal)
1. Approve configuring tasks 1 and 2 first (weekly), then 3, 4, 5 after two weeks of usage readings.
2. Name the Notion pages the tasks read and write (the bracketed items).
3. Confirm the coverage list for task 3 may be supplied as source names only.
4. Return the 20-case reply for scoring.
