# Evening editorial pilot: runbook (supervised, candidate for human review)
Revision e00fbf474 (ed-2). Semantic limits stand: structural and evidence-integrity checks only; L3 not run; every edition is read by a person before it goes anywhere. The deterministic evening edition is the fallback.

Starting prior: `shared/claude-prior-current.md` = reviewed prior A (3 judgements, 7 indicators, 4 threads) with J-A2, W-A1 and T-A2 marked "unresolved pending verification". The 10 Dec demonstration is not in it and must not get a review file. It changes only through `roll-prior`.

Daily context (built after the morning edition has been reviewed):
`claude_batch.py context --assessed "Morning edition=<reviewed morning reading copy>" [--vm-facts <counts-only operating picture>] [--leads <leads file>] --out context.md`
Evening export: `prepare --instructions docs/transform/claude-editorial-core.md docs/transform/claude-editorial-evening.md --edition evening --prompt-version ed-2 --context context.md --prior <current prior> ...` (wrapper does this; items carrying `domain: operational` are checked for representation).
On return: `claude_batch.py edition ...` writes `.edition.md`, `.integrity.json`, `.review-template.json`, `.report.json`. The reader checks the held status changes, downgraded paragraphs and open conflicts listed after the rule, asks of every paragraph "which prior statement does this contradict or supersede?" (the validator only catches conflicts the generator declares), and records the answers as hold ids in the review file; then fills the rest of the review file.
Roll forward only after review: `roll-prior --previous <current prior> --result <reply> --report <report.json> --integrity <integrity.json> --review <review.json> --tag <C,D..> --out <next prior> --leads-out <leads.md>`; it refuses on any error and writes nothing.
Rollback: pin back to f7f528225 (edition without ed-2 rules) or da2acc698 (batch only); the prior file is untouched by either.
Not authorised: unattended publication, schedule changes, new providers or spend, any change to the 05:40 morning chain.

Prior acceptance, before the first evening export: a named human reviewer (Captain or Principal) records acceptance of the prior by writing `<prior>.accepted` naming the reviewer, the time and the prior's sha256, or by running `roll-prior`, whose ledger line does this. Prod Ops verifies the hash and never writes acceptance.
Tomorrow's morning chain emits a batch-result (cb-p4) reply, not an ed-2 edition, so it has no integrity record: it feeds the evening context as assessed intelligence only. Items enter the prior from the first reviewed ed-2 edition (the evening pilot) onward.
