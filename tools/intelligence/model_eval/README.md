# Hosted model evaluation kit (Ollama Pro candidate)

Nothing here subscribes, spends or calls a hosted model by itself. 61 invented cases, deterministic scoring, one runner.

## Run

    # local baseline (held models only; long cases are slow on CPU)
    python -m tools.intelligence.model_eval.runner --model gemma3:4b --repeats 3 --call-timeout-s 3600 --max-wall-s 86400 --out ~/eval/local.jsonl
    # hosted, only after the decisions below
    OLLAMA_API_KEY=... python -m tools.intelligence.model_eval.runner --base-url https://ollama.com --evaluation-authorised \
        --model NAME --repeats 3 --price-in P --price-out P --max-cost-usd LIMIT --out ~/eval/NAME.jsonl
    python -m tools.intelligence.model_eval.summarise --candidate ~/eval/NAME.jsonl --baseline ~/eval/local.jsonl

- Without the flag and key, anything but loopback is refused. With them, only `https://ollama.com`.
- On loopback the model must be listed by `/api/tags` as held locally; cloud and forwarded models are refused.
- A run stops before a call that could pass a call, token, time or cost limit; on 401/402/403/429; after 3 consecutive errors; or if a
  hosted reply reports no usage. Calls without a usage report are charged at worst case.
- Limits are per run, not per month. Check the account balance between runs. Cost is computed from the prices you type in.
- Cloud has no enforced output schema, so replies are validated in code. The runner does not use `format`.
- One local baseline run is needed first. It has NOT been run on these cases, and should be kept clear of scheduled production work.

## Host safeguards (local runs; the runner enforces them, there is no switch to turn them off)

Checked before the first case and between cases: available memory (8 GB to start, 2 GB while running), swap in use (50%) and its growth
(512 MB), `/proc/pressure` cpu, memory and io (`some avg60` 40, 5, 20), load (1.0 per processor), `intelligence-scheduler.service` active,
and the Melbourne windows 05:30-10:30, 12:00-13:15, 14:45-15:45, 17:30-18:45 (`--block` adds one). A call that could still be running when a
window opens, judged by `--call-timeout-s`, is not started: with 3600 s that closes the hour before each window as well. Pressure pauses
the run for up to 15 minutes; a window or an inactive scheduler stops it. Every refusal, pause and stop is written to `--out` with its
reason. Thresholds are first settings, not measured limits. A local run with `--max-wall-s 86400` will stop at the next window: run it in
parts, with `--category`.

## Selection criteria (`criteria.json`, fixed 6 December 2026)

| Category (cases) | Min score | Max share of replies with a critical failure |
|---|---|---|
| classification (20), extraction (4) | 0.90 | 2%, 0% |
| conflict (6), verification (3, 15 claims) | 0.90 | 6%, 0% |
| summary (4), challenge (4), long context (2) | 0.85, 0.80, 0.80 | 0% |
| abstention (8) | 0.95 | 0% |
| grounding (10, 22 drafts) | 0.90 | 0% |

`grounding` was added on 6 December, before any run. Each case reproduces, in invented text, a failure seen in AI comparative extraction or
lesson construction. It tests whether a model rejects such a draft, not whether it would write one itself. It does not count towards the
renewal rule below.

A model is adopted for a category only if it also: ran every case 3 times; parsed on 95% or more; had 95th-percentile latency of 120 s or
less; and beat the best local model by 0.10 or more, where that local model does not itself pass. Keep the subscription past month one only
if one model, or a pair routed by category, passes at least 3 of conflict, summary, challenge, verification (`summarise` reports one model).

Baselines: the best local model per category (4 December: no local model named the 12,000 / 40,000 disagreement; summary and challenge
marginal) and, for cost only, the recorded paid Gemini pass of about US$0.18. No Gemini call is part of this evaluation.

Limits of the evidence: the sample is small, so a pass is indicative. Summary and challenge are pattern proxies: read those replies.
The cases are public in this repository.

## Terms, as read on 6 December 2026

`ollama.com` pages (pricing, terms, privacy, model library) could **not** be loaded from this host (TLS error). Only `docs.ollama.com` was read.

Read on the page:

| Fact | Source |
|---|---|
| Cloud prompts and responses are not stored or logged and never used for training; "zero data retention". Account and usage metadata are kept | [cloud FAQ](https://docs.ollama.com/cloud/faq), [FAQ](https://docs.ollama.com/faq) |
| Direct API at `https://ollama.com/api`, bearer key; keys do not expire, revoke in settings | [cloud API](https://docs.ollama.com/cloud/api), [authentication](https://docs.ollama.com/api/authentication) |
| Cloud does not support structured outputs | [structured outputs](https://docs.ollama.com/capabilities/structured-outputs) |
| Included credits reset monthly (also on annual plans); `/api/balance` shows allowance, balance and period; legacy plans have session and weekly limits | [balance](https://docs.ollama.com/api/balance) |
| `/api/usage` gives requests, tokens and cost; 10 requests a minute | [cloud usage](https://docs.ollama.com/api/cloud-usage) |
| Cloud models are retired with notice to affected users; several rounds June to September 2026; none scheduled | [lifecycle](https://docs.ollama.com/cloud/model-lifecycle) |
| 429 means too many requests | [errors](https://docs.ollama.com/api/errors) |
| `gemma4:31b` is used in the API example; `clef` (classification) needs a paid plan or credits | [cloud API](https://docs.ollama.com/cloud/api), [models](https://docs.ollama.com/cloud/models) |

**Not verified** (search-index excerpts on 6 December, pages not read; confirm in a browser before subscribing):

| Claim | Where it points |
|---|---|
| Pro US$20 a month (or US$200 a year), US$60 of included usage, no rollover; per-token charges beyond it | [pricing](https://ollama.com/pricing), [blog](https://ollama.com/blog/transparent-pricing) |
| Pro allows 3 concurrent requests | third-party pages only |
| Hosted mainly in the US, possibly routed to Europe (another page adds Singapore); partner providers bound to zero retention | [pricing](https://ollama.com/pricing) |
| Privacy policy wording is "not stored beyond the time required to fulfill the request"; users 18+ | [privacy](https://ollama.com/privacy) |
| Models and US$ per 1M in/out: gpt-oss:120b 0.15/0.60; gemma4:31b 0.14/0.40; glm-5.3 1.40/4.40; deepseek-v4-pro 1.32/3.96; kimi-k3.1-pro 2/10; kimi-k3 3/15 | [library](https://ollama.com/search?c=cloud); cached listings, possibly old |

Not known at all: rate limits for inference, refund and cancellation terms, whether overage can be switched off, human review of content,
terms for automated or professional use, context length per cloud model.

## Four-week plan (shares of the allowance `/api/balance` reports; US$ if it is US$60)

| Week | Share | Work | Exit |
|---|---|---|---|
| Before | 0 | Decisions below; local baseline; read pricing, terms and privacy in a browser | Baseline file exists |
| 1 | 15% (9) | Confirm balance and model list; `--category abstention` smoke test; one pass of up to 5 models | Shortlist of 2 |
| 2 | 30% (18) | Full 3-repeat run of the shortlist; read summary and challenge replies | Verdict per category |
| 3 | 25% (15) | Public-source trials in the adopted categories, only if decided and built (below); otherwise repeat borderline categories | Error list |
| 4 | 10% (6) | Re-run the winner to detect drift or retirement; decide renew or cancel at least 3 days before renewal | Decision |
| Held | 20% (12) | Not spent without a new decision | |

Worst case for one pass of all cases is about 65,000 input and 264,000 output tokens: about US$4.20 at 3/15, US$0.17 at 0.15/0.60
(unverified prices). Real use should be lower; at the dearest prices the worst case exceeds a week's share, so set
`--max-cost-usd` to what is left of the share. Concurrency is not needed: the runner sends one request at a time.

## What may be sent

- Now: only the built-in invented cases. The runner has no way to send anything else.
- If the owner decides so: public-source material whose publisher rules permit AI processing (`intelligence/collection_permissions.py`,
  provenance, uncertain fails closed). This needs a code change and review; it is not built.
- Never without a separate owner decision: internal records, priorities, requirements, prompts that embed them, personal details,
  publisher article text, held brief text, credentials.

## Owner decisions before day one

1. Subscribe at all, monthly or annual (recommend monthly), and who holds the account and key, and where the key is stored.
2. Accept the terms and privacy policy after reading them, including processing location (outside Australia on the evidence above).
3. Spending ceiling: the subscription only, with no purchased credits or automatic top-up (recommended).
4. Authorise hosted calls with the invented cases.
5. Whether week 3 may send public-source material, and from which sources.
6. Accept or change the thresholds, before the first hosted result.
7. The renewal date reminder and who cancels.
