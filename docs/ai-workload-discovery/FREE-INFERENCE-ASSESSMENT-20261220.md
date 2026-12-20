# Free and low-cost LLM inference and OpenLapwing: discovery evidence (20 Dec 2026)

Discovery only. No accounts, keys, external inference calls, installs, deployments or configuration changes were made.
Durable decision record: Notion, Agent Documents, "TJRHQ Free LLM Inference and Lapwing: Assessment and Decision (20 Dec 2026)".

## Decision

- OpenLapwing: no further action. It duplicates routing, fallback and logging that TJRHQ already has, and adds a second credential store and an opt-out telemetry client.
- Free providers: defer. Re-open only inside P2.3 model and compute allocation, after P2.2 is GREEN and a clean 30-day call ledger exists.
- Avoidable marginal spend today is close to zero, so cost saving is not a reason to change anything.

## Current-state evidence (this repository, read at e7e15c47d)

| Item | Evidence | Source |
| --- | --- | --- |
| Central routing and fallback exist | Model Router plus shared provider chain (Gemini, Mistral, Ollama) under ADR-024; LiteLLM is already an optional candidate slot | `docs/ai-workload-discovery/AI-PATHWAY-MAP.md`, `core/llm/provider_chain.py`, `README.md` |
| Data-class and route policy exist | `public-source` vs `internal-records`; routes `deterministic`, `local`, `free`, `paid`; "a free key never makes a task eligible"; no external provider approved for internal data | `core/llm/paid_policy.py` |
| Cloud egress is guarded and fails closed | Prompt-injection rail, Presidio PII/PHI redaction, output rail; roughly 45 to 90 s per call on this CPU-only host because the rails run on local Ollama | `core/llm/provider_chain.py` docstring |
| Most AI workloads are suspended | AI-18 to AI-36, X-01 to X-03 suspended or dormant; active ones are PDB narratives (degraded), signal scoring, health narrative and curation, emergency alert summary | `AI-WORKLOAD-REGISTER.csv` |
| No clean spend baseline | 1,007 test records contaminate the call log; exact spend per pathway unavailable | `AI-RESOURCE-ASSESSMENT.md` |
| Local latency driver | One call: 71.4 s of 72.6 s spent in prompt evaluation for 2,286 tokens (about 98.4%) | `AI-RESOURCE-ASSESSMENT.md` |
| Binding constraint is quality, not cost | Zero usable cloud Reason/Synthesise replies under the corrected validator; deterministic editions are the interim operating model | Notion, North Star and Outcome Delivery Plan (P2 rows) |

Commercial position recorded in the North Star plan (10 Dec, Principal-confirmed): VM EUR 20.60/month; target AUD 50 to 60/month for VM plus incremental infrastructure, excluding subscriptions; avoid paid Gemini; Ollama Pro with USD 60 monthly usage allowance; Claude Max API balance USD 100 expiring 8 Jan 2027; no OpenAI API.

## Provider evidence (official pages, read 20 Dec 2026)

| Provider | Recurring free? | Limits seen | Data handling on free use | Disposition |
| --- | --- | --- | --- | --- |
| Ollama Cloud (existing Pro plan) | Already paid subscription | Session and weekly limits; USD 60 monthly allowance | Already in estate and already guarded | Use first: existing capacity |
| Groq | Yes | Docs table shows 10 RPM, 100 RPD, 8K TPM, 200K TPD for gpt-oss-120b/20b and qwen3.8-27b; page is ambiguous between Free and Developer plan, so confirm in the account | No retention by default; up to 30 days for abuse monitoring; Zero Data Retention available to all customers; US storage | Shortlist |
| Cloudflare Workers AI | Yes | 10,000 Neurons/day, resets 00:00 UTC; Workers Free cannot exceed it; USD 0.011 per 1,000 Neurons above on Workers Paid | Does not train on customer content; no retention after the request for stateless calls | Shortlist |
| Google Gemini API (unpaid tier) | Yes, per-model and per-project limits | Varies | Content used to improve products; human reviewers may read inputs and outputs; "Do not submit sensitive, confidential, or personal information" | Shortlist for public-source only; already integrated |
| OpenRouter `:free` | Yes, with a quirk | 20 RPM; 50 RPD, or 1,000 RPD once 10 credits have been bought | Separate training opt-out for free models; some endpoint policies "Unknown" | Shortlist for secondary QA only, with training opt-out and a pinned model |
| Mistral Experiment | Free plan | Not published | "API requests made under the Experiment plan may be used to train Mistral's models"; an independent 12 Dec review reported HTTP 402 | Exclude |
| Cohere trial | Trial key | 20 RPM chat, 1,000 calls/month | Trial positioned against paid production keys | Exclude |
| NVIDIA build.nvidia.com | Unclear | 40 RPM reported | Production use not confirmed; only community answers found | Exclude until terms are read |
| Long-tail catalogue entries (LLM7, Agnes, Gonka, Chutes and others) | Varies | Varies | Unknown provenance | Exclude |

Catalogue quality: awesome-freellm-apis gives no data-retention or training information for any provider, labels Grok's USD 25/month credit as "permanent", and states three different provider/model counts on one page. Treat it as a lead list, not evidence.

## OpenLapwing review (clone of main at 583fc7e5e, 19 Dec 2026)

- Purpose: desktop console and local gateway that points coding agents (Claude Code, Codex, OpenCode) at many upstreams. It is not designed for a headless batch pipeline.
- Maturity: v0.1.16; v0.1.11 and v0.1.12 both released 13 Dec; rebranded on 13 Dec; 26 stars, 3 forks, 58 commits per GitHub; 162 Go files, 65 test files; MIT; Go 1.27 with a small dependency set (modernc sqlite, go-toml, klauspost/compress).
- Credentials: provider keys in `~/.lapwing/gateway.db` at 0600; encrypted backups (PBKDF2-SHA256, AES-256-GCM). This is a second secrets store beside the estate's existing isolation work.
- Inbound auth: with no master key set, any loopback caller is accepted (`internal/server/server.go`, `authenticate`). On a shared VM any local process could spend the stored keys. The key is also accepted as a `?key=` query parameter, which tends to end up in logs.
- Telemetry: anonymous usage telemetry defaults to on (`TelemetryEnabled: BoolPtr(true)` in `internal/config/backup.go`); the receiver is injected into release builds; disable with `DO_NOT_TRACK=1` or `LAPWING_TELEMETRY=0`.
- Other outbound paths: optional FreeLLM.net account that can import keys from a cloud vault; a self-updater (`internal/updater`).
- Failover semantics: 429 or upstream error moves the request to another upstream. For TJRHQ that would silently change model family mid-task, which breaks validator calibration and the model-family independence the P2.2 L3 harness depends on.
- Not done: no build, no run, no dependency vulnerability scan. Not warranted given the architectural disposition.

## Indicative economics

Assumptions (illustrative, not measured): 500 public-source items a day for classification or tagging, 600 input and 100 output tokens each.

| Option | Daily load | Fits free tier? | Paid equivalent |
| --- | --- | --- | --- |
| Workers AI `@cf/qwen/qwen3-30b-a3b-fp8` (4,625 in / 30,475 out Neurons per M tokens) | about 2,900 Neurons | Yes, about 29% of 10,000 | about USD 0.03/day, under USD 1/month |
| Workers AI `@cf/meta/llama-3.1-8b-instruct` (25,608 / 75,147) | about 11,400 Neurons | No, needs Workers Paid | small |
| Groq gpt-oss-20b at 200K TPD | 350K tokens | No; about 280 items/day at this size | n/a |

Current marginal cost of the same work is close to zero: it runs on the fixed-cost VM (local qwen3:8b), inside the Ollama Pro allowance, or deterministically. So the realistic monthly saving is USD 0 to 5. Against that: one provider integration through the shared chain (estimate 1 to 2 agent-days), at least one independent assurance cycle, credential handling, quota monitoring and free-roster churn.

Latency is not a clear win either: every cloud call already pays 45 to 90 s of local guard processing, so moving short public-source calls off local inference does not remove the CPU cost.

## Where a free provider could add value later

1. A second, independent model family for P2.2/P2.3 verification votes on synthetic or open-licence fixtures, if Ollama Cloud models do not give enough family diversity.
2. Overflow when the Ollama Pro allowance runs out, measured from the ledger rather than assumed.
3. Short public-source extraction, but only if the guard cost per call is addressed within the existing control design.

## Evaluation plan (only when re-opened under P2.3)

Pre-conditions: P2.2 GREEN; clean 30-day ledger; Principal creates the accounts and keys (Groq with ZDR on, Cloudflare Workers AI); keys held in the existing secret store, never in Notion or git.

Method: run through the existing provider chain and `free` route on 200 synthetic or open-licence items with labelled answers. No production prompts, no internal records, no scheduler changes.

Acceptance criteria:

- Structured-output validity at least 99%.
- Field-level precision and recall at least 95%.
- Zero unsupported claims passing the evidence gate (same bar as P2.2).
- End-to-end p95, guard included, at most 10 s for extraction (AI-RESOURCE-ASSESSMENT budget).
- At least 98% of calls complete within the free quota over 7 days.
- Measured avoided cost or freed capacity exceeds the ongoing maintenance estimate; under AUD 10/month avoided does not justify a new provider on cost grounds alone.

Any criterion missed: no further action.

## Sources

- https://github.com/open-free-llm-api
- https://github.com/open-free-llm-api/awesome-freellm-apis
- https://github.com/open-free-llm-api/openlapwing
- https://console.groq.com/docs/rate-limits
- https://console.groq.com/docs/your-data
- https://developers.cloudflare.com/workers-ai/platform/pricing/
- https://developers.cloudflare.com/workers-ai/privacy/
- https://ai.google.dev/gemini-api/terms
- https://openrouter.ai/docs/api-reference/limits
- https://openrouter.ai/docs/guides/privacy/provider-logging
- https://help.mistral.ai/en/articles/455206-how-can-i-try-the-api-for-free-with-the-experiment-plan
- https://docs.cohere.com/docs/rate-limits
- https://forums.developer.nvidia.com/t/is-nim-free/369368
