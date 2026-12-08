# Controlled AI Suspension Package

Status: proposal for approval; read-only assessment. No configuration was changed.

The target state for non-priority workloads is zero automated inference. “Local-only” is a processing-location control, not suspension; a local model invocation remains prohibited for a suspended workload.

## Scope

Priority AI remains limited to intelligence publication, intelligence assessment/investigation/reasoning, health intelligence, and emergency alerts. Deterministic monitoring, security testing, data collection, storage, backups, required delivery mechanisms, and Chatterbox audio delivery remain outside suspension.

## Smallest reversible controls

| Workload | Existing effective control / proposed control | Shared dependencies | Expected reduction | Verification | Rollback / exception |
|---|---|---|---|---|---|
| AI-18 infrastructure narrative | Keep existing `mission-engineering-dispatch`/engineering suspension where active; do not remove telemetry | Tier 0 infrastructure metrics and engineering handoff | Avoid narrative inference and retries | timer/unit state; no route calls; telemetry continues | Re-enable existing timer; approval required |
| AI-19 Commander synthesis | Keep conversational/synthesis routes disabled or local-only; no new control | Priority brief data may remain available | Avoid synthesis calls | route counters and deterministic status checks | restore existing route by approval |
| AI-20–AI-22 XO/Telegram | Keep current local-only/contained state and disable inference trigger if already present; preserve bot delivery/status | Telegram delivery, deterministic commands, links | Avoid conversational inference/provider tokens | inspect route counters and bot health without message generation | restore existing flag/route by approval |
| AI-23 capture enrichment | Keep `capture-enrichment.timer` disabled; preserve queue/storage | Capture ingestion, database, backups | Avoid direct Ollama calls and retries | timer disabled; queue count stable; no provider calls | `systemctl enable --now capture-enrichment.timer` under approval |
| AI-24 content generation/review | Keep Vercel/LCARS workbench suspended and content worker disabled | Stored content, delivery, retirement controls | Avoid generation/review/polish calls | UI/project state and worker/timer state | restore existing deployment/worker only by approval |
| AI-25 mission generation | Keep `mission-engineering-dispatch.timer` disabled; preserve mission registry | Mission records and deterministic dispatch | Avoid mission-generation inference | timer state; registry writes/dispatch controls remain | enable existing timer; approval required |
| AI-26 engineering review | Keep engineering batch timer disabled and direct cloud providers contained | Engineering queue, validators, handoff delivery | Avoid automated review/provider tokens | timer state, queue/validator health | restore existing timer/provider route by approval |
| AI-34–AI-35 Human Systems AI | Suspend human-systems AI narrative path; retain health records and deterministic trends | Health storage, bridge, backups | Avoid AI reporting calls | scheduler state; records and deterministic trend jobs continue | restore existing route by approval |
| AI-36 REVS agents | Keep development/assurance-only state; no production activation | Content repository and tests | Avoid agent calls | no active production trigger; tests remain available | owner approval only |
| X-01 embeddings/memory | Keep `memory-nightly-consolidation.timer` disabled and advisory embedding path degraded/keyword-only | Source corpus, keyword retrieval, storage | Avoid embedding calls and failed retries | timer/path state; keyword recall works | restore existing timer/path only after authority approval |
| X-02–X-03 self-improvement/HQ evolution | Keep existing timers disabled | Registers, dashboards, deterministic controls | Avoid analysis/evolution provider calls | timer state; registers remain readable | enable existing timer by approval |
| X-05 Chatterbox | No suspension; preserve retained specialist service | Approved audio delivery and scheduler | No reduction proposed | service health and key containment | existing service rollback only if separately approved |

## Invocation-path checks

- Scheduled: inspect existing systemd timers, crontab and service drop-ins; do not add a second scheduler control.
- Event-driven: inspect route allowlists, worker queues, webhook/Telegram triggers and fallback chains; verify suspended routes fail closed or remain queued.
- Manual: provider keys and wrappers remain a residual risk; suspension is incomplete until manual invocation is denied or explicitly authorised.
- Indirect: verify shared Model Router tasks, provider-chain fallbacks, agent clients, portal proxies and direct Ollama/SDK paths.
- Fallback: verify a suspended primary cannot silently fall through to an external provider; deterministic or queued outcomes are acceptable.

## Exceptions requiring approval

Any restoration of XO/conversation, engineering review, mission generation, self-improvement/HQ evolution, capture enrichment, content AI, Human Systems AI, embeddings, or legacy/workbench AI requires explicit approval, data-class authority, route/provider identity, rollback plan and post-change verification. Chatterbox is retained as the approved specialist exception.

## Rollback principle

Rollback uses the existing service/timer/drop-in restoration procedures documented in Prod Ops containment records. No code deletion, database mutation, credential deletion, model change, or new infrastructure is part of this package.

## Independent assurance status

Prod Ops owns implementation. Codex has not changed configuration and has not independently asserted that effective runtime suspension is complete. The retained evidence supports the existence of containment controls and reports that provider variables were emptied after Infisical injection on restarted services. Closure still requires a metadata-only runtime export showing service environments after injection, all enabled timers/crons, router allowlists, direct-provider callers, fallback routes, and active model allocations. Until that export is available, manual wrappers, direct clients, and precedence errors remain open invocation risks.
