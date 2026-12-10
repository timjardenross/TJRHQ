# Evening editorial pilot: runbook (supervised, candidate for human review)
Revision e00fbf474 (ed-2). Semantic limits stand: structural and evidence-integrity checks only; L3 not run; every edition is read by a person before it goes anywhere. The deterministic evening edition is the fallback.

Starting prior: `shared/claude-prior-current.md` = reviewed prior A (3 judgements, 7 indicators, 4 threads) with J-A2, W-A1 and T-A2 marked "unresolved pending verification". The 10 Dec demonstration is not in it and must not get a review file. It changes only through `roll-prior`.

Daily context (built after the morning edition has been reviewed):
`claude_batch.py context --assessed "Morning edition=<reviewed morning reading copy>" [--vm-facts <counts-only operating picture>] [--leads <leads file>] --out context.md`
Evening export: `prepare --instructions docs/transform/claude-editorial-core.md docs/transform/claude-editorial-evening.md --edition evening --prompt-version ed-2 --context context.md --prior <current prior> ...` (wrapper does this; items carrying `domain: operational` are checked for representation).
On return: `claude_batch.py edition ...` writes `.edition.md`, `.integrity.json`, `.review-template.json`, `.report.json`. The reader checks the held status changes, downgraded paragraphs and open conflicts listed after the rule, then fills the review file.
Roll forward only after review: `roll-prior --previous <current prior> --result <reply> --report <report.json> --integrity <integrity.json> --review <review.json> --tag <C,D..> --out <next prior> --leads-out <leads.md>`; it refuses on any error and writes nothing.
Rollback: pin back to f7f528225 (edition without ed-2 rules) or da2acc698 (batch only); the prior file is untouched by either.
Not authorised: unattended publication, schedule changes, new providers or spend, any change to the 05:40 morning chain.
