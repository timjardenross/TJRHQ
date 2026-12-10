# P2.2 completion: execution options on existing subscriptions (Transform draft for the joint recommendation, 10 Dec 2026)
No cloud inference or API spend is authorised by this document. Cells marked **PO** are for Prod Ops to verify (model availability, allowance, metering); I have not assumed them.

## 1. Work to be executed (volumes recalculated)
| Item | Jobs | Votes each | Calls |
|---|---|---|---|
| My labelled, mutant and probe jobs that reach L3 | 123 | 2 | about 240 (8 jobs have one independent vote) |
| Prompt development on the dev split, at most 3 revisions | about 40 | 2 | up to 240 |
| Prod Ops independent set (at least 150 adversarial plus faithful, paraphrase, multi-sentence and attribution controls; assume 250 to 300) | 250 to 300 | 2 | 500 to 600 |
| **Total** | | | **about 1,000 calls, at most 1,100** |
Per call: about 600 to 900 input tokens, 12 to 40 output (compact `l3-p2` format). Total about 0.7 to 0.9 million input and under 50,000 output tokens. Outputs are single lines, so latency is dominated by prompt processing, not generation.
Rights for every option: the material is synthetic fixtures and Prod Ops' hand-written synthetic cases only; the independent set goes only to a pathway the Captain has approved, from Prod Ops' side, never through Transform; raw replies, model identities, prompt versions and timings are kept locally.

## 2. Options
| | A. Two families on Ollama Pro cloud | B. Claude Max batches plus one Ollama Pro vote | C. Claude Max plus a lightweight local model | D. Claude API credits (targeted) |
|---|---|---|---|---|
| Models and independence | Two cloud models from two families, neither the family that wrote a given claim. Known from the earlier evaluation: gpt-oss:20b and 120b (OpenAI-origin; wrote 36 of the stored claims). A second family on the cloud list: **PO to confirm** | Claude (Anthropic family, wrote none of the stored replies) plus one cloud family not equal to the claim's | Claude plus a 2B to 4B local model (gemma3:4b, phi4-mini; phi4-mini wrote 14 claims) | Claude via API: same family and quality as Claude Max, automated |
| Calls | about 1,000, automated | Claude: all jobs in manual batches of 20 to 25 (about 25 to 30 pastes for 550 to 650 cases) plus about 500 automated cloud calls | Claude as B plus about 500 local calls | about 500 to 600 automated calls |
| Tokens | 0.7 to 0.9 M in, under 50 k out | Half of that on each side | Local: no allowance; Claude Max: **unmeasured** | 0.35 to 0.45 M in per vote (a single Claude vote) |
| Allowance | Ollama Pro US$60 a month "included usage, no hourly or weekly limits"; remaining allowance and metering: **PO** | Ollama half as A; Claude Max consumption unmeasured (the 20-case trial reading was not supplied) | None for local; Claude Max unmeasured | US$100 credits expire 8 Jan 2027; per-call cost at published rates is small (my estimate: single-digit US dollars; verify against the current price list) |
| Cost | Inside the subscription if the allowance holds; no overage | Inside subscriptions | Inside subscriptions | Spends credits; the Captain's rule: only if specifically authorised |
| Duration | Estimate 1 to 3 hours of wall time, sequential, from the earlier cloud latencies; **PO to measure** on a small authorised call | Days of Principal time (about 25 to 30 manual pastes) plus the cloud half | Local half: about 55 s a warm call extrapolated from the 12B result (165 s), so 7 to 8 hours for 500 calls at load: **not authorised to measure; not recommended** | 1 to 2 hours |
| Manual or automated | Fully automated by Prod Ops | Claude manual (Principal), cloud automated | Claude manual, local automated | Fully automated |
| Meets independent acceptance? | Yes if two families are available and each vote is a model of adequate strength; two-vote rule as built; independent set stays with Prod Ops | Yes in principle, but the independent set would go to Claude through the Principal, which the Captain must approve; slowest | Weak local vote lowers recall, raises refusal; adds load | Single strong vote only, so a second family is still needed |
| Operational impact | None on the VM (outbound HTTPS only); respects protected windows | None on the VM | VM load (peak 17 on 8 vCPUs for a 12B; a 4B would be lighter but untested) | None on the VM |

## 3. Recommendation
**Preferred: A, two model families on Ollama Pro cloud**, executed only by Prod Ops, synthetic material only, after the Principal approves the route. It is the only option that is automated, needs no VM capacity, spends no credits, and can finish the volume in hours rather than days. Claude Max stays an optional adjudicator on small dev batches. Conditions before execution: PO confirms a second non-OpenAI-family model on the cloud list, the remaining allowance and the plan's metering; the cloud route is enabled for synthetic evaluation under Prod Ops control; the independent set is released to it only on the Captain's approval; first a dev-split run of at most 3 prompt revisions to freeze models and prompt.
**Fallback: B**, Claude Max batches for one vote paired with one Ollama Pro vote, used if only one cloud family is usable. It costs Principal time (about 25 to 30 pastes), exposes the withheld set to a manual route only if the Captain approves that, and has the unmeasured Claude Max consumption.
**Not recommended now:** C (local load, weak voter, not authorised to measure); D unless the Principal chooses to spend credits that expire on 8 Jan (it is the quickest automated single strong vote; it still needs a second family).

## 4. What each option can and cannot establish
Acceptance still requires zero unsupported accepted on the independent set, at most 20 % false refusal and the usefulness measure. The Claude dev trial (2 of 11 unsupported accepted, both attribution or derivation) shows one strong vote is not enough; two-vote agreement is a control, not proof, and the independent set decides. If two families both accept an attribution-dropped claim, the result is a HOLD and the finding goes to P2.3, not to rule tuning.

## 5. Decisions needed from the Principal
Approve option A with fallback B; approve the Ollama Pro cloud route for synthetic evaluation only (Prod Ops executes); confirm no Claude API spend (option D stays closed).
