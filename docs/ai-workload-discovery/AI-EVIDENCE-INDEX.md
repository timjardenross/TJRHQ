# Evidence index and limitations

| ID | Source | Coverage / observation | Use | Limitation |
|---|---|---|---|---|
| E-01 | `/root/intelligence-cases/code` | inspected current-looking repository worktree | architecture, providers, routes | worktree/deployment identity not proven |
| E-02 | `containment/evidence/router_call_log.jsonl` | 2026-07-30 to 2026-11-27 | route/model/timing/token outcome metadata | caller identity and cost incomplete |
| E-03 | `journal-ollama.log.gz` | retained Nov evidence, through 2026-11-27 | local request/timing metadata | compressed operational extract, not complete current journal |
| E-04 | `journal-model-router.log.gz` | retained Nov evidence | startup, refusals, held payloads | not full request ledger |
| E-05 | service journals for scheduler, capture, health, HQ, self-improvement, LCARS, TTS-related drop-ins | retained Nov evidence | deployment/activation and fallback clues | service success does not prove model success |
| E-06 | `/root/prodops-assurance/containment/preview` drop-ins | containment configuration snapshot | disabled/restricted surfaces | preview/before-state, not current effective state |
| E-07 | host commands `uname/nproc/free/swapon/df` | 2026-12-08 point snapshot | capacity context | no historical attribution |
| E-08 | existing LCARS retirement register and operational records | Dec 2026 document evidence | legacy status | not independently verified against live deployment |
| E-09 | `/root/prodops-assurance/exposure-investigation/EXPOSURE-INVESTIGATION.md` | Prod Ops historical exposure register, through 27-Nov | confirmed/inferred/potential provider activity | counts and categories only; sensitive payloads intentionally excluded |
| E-10 | `/root/prodops-assurance/containment/REPORT.md` and `PRIVACY-STATUS.md` | containment outcome and current gaps | execution-location/control assessment | operational state after containment, not a clean historical ledger |
| E-11 | `/root/prodops-assurance/egress/REPORT.md` | route-level egress findings and test results | direct/bypass/provider analysis | some report text is agent-produced; tests use synthetic data/stubs |
| E-12 | ADR-024, ADR-032, ADR-033, ADR-034 and ADR-031 | accepted/reconstructed architecture decisions | strategic population and duplication analysis | ADR-031 is explicitly low-confidence/reconstructed |
| E-13 | `/root/prodops-assurance/lcars-retirement-register-2026-12-04.md` | current retirement/retention decisions | LCARS/workbench/TTS disposition | read-only closure register; destructive decisions remain Captain-owned |

## Reproducibility

The findings were produced with bounded local `rg`, `find`, `zgrep`, `jq`, and host metadata inspection. No network calls, model calls, service restarts, configuration changes, database writes, or model downloads were performed. Raw logs are not copied into this pack.

## Completeness limits

The retained operational evidence ends 2026-11-27, so current 7-day execution and post-27-November failure rates are unknown. The repository contains multiple worktrees/releases; a single authoritative deployed commit was not available. Systemd unit listings and current Ollama model inventory were not available as retained metadata. Exact external spend, CPU-seconds, RSS, swap deltas, queue time, and accepted-output rates are unavailable for most pathways.

The preserved call log is contaminated by 1,007 test-generated records identified by Prod Ops. Original evidence is preserved and not modified. Because a deterministic record-level classifier was not supplied, metrics in this pack are classified as confirmed production, confirmed test, mixed, or unknown only where the evidence supports that distinction. The 561 versus 564 health-curation discrepancy remains unresolved.

## Handover reconciliation

Received and usable: preserved incident/containment reports, exposure register, router/journal evidence through 2026-11-27, the LCARS retirement register through 2026-12-04, and the strategic/ADR material listed above. Incorporated: confirmed cloud-tagged health execution, containment states, Vercel suspension, Chatterbox retention, ADR-024/032/033/034 implications, and the test-contamination limitation.

Not received or not independently accessible as a clean handover: post-27-November per-path production counters, current deployed commit/configuration export for all services, current installed-model inventory with effective parameters, and provider expenditure/quota records. The handover therefore closes historical architecture and control questions but not current 7/30/90-day operational reconciliation.

The latest direction adds a further assurance boundary: no post-suspension effective-runtime snapshot was available to Codex. Prod Ops reports controls and containment outcomes, but repository configuration alone cannot prove suspension because Infisical injection precedence, manual wrappers, direct clients and fallback routes can bypass lower-precedence settings.

The reported health counts measure different populations: 574 is the separate reported incident total; 564 is the exposure-register count for health signals in the stated period; 561 is the count of successful direct `gpt-oss:20b-cloud` records visible in the preserved router log. They must not be subtracted or merged without the missing three-way join key and inclusion rules.

