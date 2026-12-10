# Claude batch exchange: minimum viable contract (Transform side; Prod Ops owns the implementation)

One contract for manual paste today and the Notion-mediated exchange later. The transport changes; these fields and checks do not.

## Request (VM -> Claude)
| Field | Rule |
|---|---|
| `batch_id` | `b<UTC yyyymmddThhmm>-<6 hex of item refs>`; unique; idempotency key for everything below |
| `prompt_version` | `cb-p4`; the instructions text is part of the request, never assumed |
| `schema` | `batch-result-1` |
| `prior_ids` | ids of the reviewed standing context in the request (J-, W-, T-); the reply may only refer to these |
| `items` | opaque `item_ref`, source, date, title, text (empty for headline-only), link; only rights-cleared records; size-capped (about 250 items, 120k characters) |
| `created`, `window` | creation time; collection window; fresh 24 h items first |
| `rights_note` | statement that only cleared records are included; headline-only records carry title, date and link only |
The manifest (batch_id, per-item hash, rights class, prior_ids, prompt version, exclusion counts) stays on the VM and is what the reply is validated against.

## Result (Claude -> VM)
One JSON object, `batch-result-1`, echoing `batch_id`. Required top-level keys may be empty lists: executive, items (relevance 2 and 3 only), connections, risks, judgements, watch, gaps, synthesis (summary, threads, judgement_changes), indicator_updates, discovered, abstained. Every evidence object is a verbatim quote of 3 to 25 words from one batch item; discovered sources carry id, source, link, quote of at most 30 words. Prior items are answered by `prior_id`.

## Acknowledgement and state (VM side)
States: `pending` -> `claimed` -> `returned` -> `validated` | `rejected`; `acked` once the VM has written the report. Ack record: batch_id, time, report path. A second result for an acked batch is refused (duplicate guard, exists in `claude_batch.py validate`).

## Failure handling
| Failure | Handling |
|---|---|
| Reply not valid JSON, wrong `batch_id`, wrong `schema` | `rejected`, nothing incorporated, reason recorded; one retry with the same batch_id allowed |
| Reply cut off | Principal says "continue"; fence lines are dropped and the parts parse as one object; still invalid -> rejected, not repaired |
| Unknown `item_ref`, unknown `prior_id`, bad relevance or confidence | listed as structural errors; the rest of the batch is still processed; the bad part is not used |
| Quote not verbatim or refused by the evidence gate | held or rejected evidence with reasons; never promoted; generated text stays labelled |
| Unknown fields, malformed parts | kept as unresolved items, not dropped silently, not promoted |
| No reply by the cut-off | candidate not produced; the deterministic edition publishes unchanged |
| Stale claim | returns to `pending`, at most two retries (Prod Ops mechanism) |

## Control points (unchanged)
Rights gate at export. Evidence gate at intake (frozen). Human review before any use; candidate beside the deterministic edition; no unattended publication. Outputs are local, mode 600, and are not copied or sent off the VM with links or publisher text.

## Daily operation (Transform tools; Prod Ops wraps them)
`prepare --prior` (request) -> paste -> reply saved -> `process --treat-public-as-permitted` (validate, ack, metrics, brief and audit candidate) -> review -> deliver.
Measurement per batch (metrics log): items, input size estimate, returned items, quotes accepted/held/rejected, generated items citing accepted evidence, minutes of Principal time, Claude Max usage reading.
