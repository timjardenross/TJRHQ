# AI resource assessment

## Host snapshot

Evidence collected read-only on 2026-12-08 from the assessment VM: x86_64 Linux 6.8; 8 logical CPUs; 23 GiB RAM; 8 GiB swap, 4.4 GiB used at inspection; root filesystem 388 GiB with 194 GiB available. This is a point-in-time host snapshot, not transaction attribution.

## Inference evidence

Retained Ollama journal evidence contains response timing fields. A 2026-11-27 call shows prompt evaluation 71,395.85 ms for 2,286 prompt tokens, generation 1,159.63 ms for 2 tokens, and total 72,555.49 ms; the HTTP request completed in about 85 seconds. This directly supports failure against a 60-second budget for long prompts. Other retained entries show 27–42 second cold-load reports in prior operational material, but no new benchmark was run.

The router call log records token counts and elapsed duration for some routes. It does not provide reliable CPU-seconds, peak RSS, swap deltas, queue wait, or spend per functional transaction. Host-wide memory and swap therefore must not be attributed to individual workloads.

## Resource conclusions

- Long-context local Ollama calls are the clearest CPU/latency risk.
- Embedding failures are primarily an authentication/availability issue in evidence, with keyword fallback; resource cost is not measured.
- External Gemini/Mistral latency and allowance are separate from local CPU but exact spend is absent.
- Chatterbox TTS must be measured separately from LLM workloads.
- The greatest evidenced external call volume is health curation via `gpt-oss:20b-cloud` (561 successful direct log records; 564 reported in the incident register). The greatest evidenced local latency risk remains long-context Qwen3:8B/Ollama execution.
- The 1,007 test-generated records contaminate production call-log totals. No expenditure or resource rate is published as clean unless the record class is known.
- One retained local example spent 71,395.85 ms in prompt evaluation out of 72,555.49 ms total: approximately 98.4% of measured processing time. This is a workload observation, not a universal model characteristic.
- Prod Ops also reports a `gemma4:12b` local timeout. It is retained as evidence of local resource risk only; it is not a model recommendation or benchmark result.
- Minimum future telemetry: request ID, caller, route, provider/model, queue wait, load/prompt/generation/total durations, prompt/eval token counts, CPU time, peak RSS, swap delta, retry/fallback chain, validation result, delivery result, and cost/quota metadata.

## Resource waste

Confirmed waste classes are: cloud calls that were rejected after transmission; cloud health-curation calls involving a restricted context class; local retries and fallback attempts without accepted output; embedding calls that failed authentication and fell back to keywords; and guardrail calls that consumed long durations without a functional output. Exact CPU-seconds, memory, and spend by pathway remain unavailable.

## Future benchmark requirements (no benchmark run)

Evaluate cold load, warm execution, prompt evaluation, output generation, context length, deterministic preprocessing, accepted-output quality, and end-to-end service latency separately. Suggested workload budgets are workload-specific: structured extraction/classification ≤10s; short narrative ≤30s; bounded conversation ≤30s p95; complex synthesis uses an explicit asynchronous budget and quality gate rather than an assumed 60s target; embeddings are measured by retrieval quality and latency separately. Record p50/p95, timeout rate, accepted-output rate, peak RSS, CPU time, and retry overhead.

