"""
LLM provider chain for the daily Captain's Brief digest narrative generation
(2026-08-22: generalized from OR/banking-only narrative to the full daily
digest — world news + every tracked personal domain). Used ONLY for
narrative sections (not classification/ranking).

Provider order (MSN-0209 — local-first):
  0. Model Router :8891/api/model/intelligence-brief (local, preferred — 80% of briefs)
  1. Mistral 4-stage pipeline (cloud + web search — for enriched runs when router unavailable)
       Stage 1 — Research Scout   : synthesise raw events into research package
       Stage 2 — TAO              : challenge + compress (web search OFF)
       Stage 3 — Briefing Officer : produce final executive brief JSON
  2. Gemini 2.5 Flash             (cloud overflow)
  3. Mistral Small                (cloud overflow)
  4. Ollama qwen3:8b              (local last resort)

If all LLM providers fail:
  - Events are still collected, classified, ranked, and persisted
  - Brief is generated with narrative_available=False
  - Narrative sections are explicitly None
"""

import json
import logging
import os
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from mistralai import Mistral

from core.llm.provider_chain import (
    LLMCallResult,
    call_gemini,
    call_mistral,
    call_ollama,
    screen_inbound,
    screen_outbound,
)
from core.security import personal_data_policy
from intelligence.config import (
    GEMINI_API_KEY,
    MISTRAL_API_KEY,
    MISTRAL_BRIEFING_AGENT_ID,
    MISTRAL_BRIEFING_AGENT_VERSION,
    MISTRAL_CHALLENGE_AGENT_ID,
    MISTRAL_CHALLENGE_AGENT_VERSION,
    MISTRAL_DECOMPOSITION_AGENT_ID,
    MISTRAL_DECOMPOSITION_AGENT_VERSION,
    MISTRAL_ENGINEERING_AGENT_ID,
    MISTRAL_ENGINEERING_AGENT_VERSION,
    MISTRAL_QA_AGENT_ID,
    MISTRAL_QA_AGENT_VERSION,
    MISTRAL_RESEARCH_AGENT_ID,
    MISTRAL_RESEARCH_AGENT_VERSION,
    MISTRAL_TAO_AGENT_ID,
    MISTRAL_TAO_AGENT_VERSION,
    MODEL_ROUTER_URL,
    OLLAMA_BASE_URL,
    OLLAMA_MODEL,
)

log = logging.getLogger(__name__)


BRIEF_WORKLOAD = "intelligence-brief"


def _ollama_cloud_enabled() -> bool:
    """Off unless this scheduler unit sets OLLAMA_CLOUD_NARRATIVE=1 (go-live drop-in only)."""
    return os.environ.get("OLLAMA_CLOUD_NARRATIVE", "").strip() == "1"


def _may_use_external(*texts: str) -> bool:
    """False when any text carries personal health content (or cannot be classified) and the Captain has not opted in.
    Fails closed: a detector error is treated as 'personal'."""
    if personal_data_policy.external_ai_allowed():
        return True
    try:
        return not any(personal_data_policy.contains_personal_health(t) for t in texts)
    except Exception:  # noqa: BLE001 - fail closed: unclassifiable text is treated as personal and stays on this host
        return False

# 2026-08-22: generalized from a banking/CPS230-only frame to the daily
# educational digest frame. This is the same LLM call chain (Model Router →
# Mistral 4-stage agents → Gemini → Mistral Small → Ollama below) — only the
# framing changed, so every provider in the chain picks it up for free.
_SYSTEM_PROMPT = """You are Captain TJR's daily briefing officer aboard USS Starship Endeavour.
You are generating a daily digest to help him stay educated and informed on what
is happening today — across the wider world (from OSINT/news sources) and across
his own tracked domains (health, engineering, operational resilience, learning,
opportunities).

Rules:
- Only synthesise from the event data provided. Do not invent incidents.
- Be concise, factual, plain English — written to inform and educate, not just alert.
- Explain WHY something matters, not just what happened, so it's genuinely educational.
- Cover every domain present in the input; don't let one domain (e.g. banking/cyber
  OSINT) crowd out the others if multiple are present.
- Use present tense for ongoing events, past tense for resolved events.
- Do not include caveats about your own uncertainty — that is handled by the confidence score.
"""


def _env_int(name: str, default: int) -> int:
    value = os.environ.get(name, "").strip()
    return int(value) if value.isdigit() and int(value) > 0 else default


class LLMProvider:
    """Attempts each provider in preference order. Never raises — returns None on total failure."""

    def __init__(self) -> None:
        # Set by generate() (via _gemini/_mistral/_ollama/_model_router/
        # _mistral_pipeline) right before it returns text, so a caller that
        # needs cost-governance data (token usage, resolved model) can read
        # it immediately after calling generate() without generate() itself
        # having to change its public (text, provider_name) return shape —
        # that shape has ~10 existing callers that only want the text.
        self.last_usage: LLMCallResult | None = None

    def check_brief_quality(self, brief_text: str) -> str | None:
        """
        2026-08-22: post-generation sanity check via the QA Validation
        Officer agent — a real LLM pass, not the pure-Python heuristics
        intelligence/audit/brief_qa_agent.py runs (which have no LLM in them
        at all). Non-blocking by design: the caller only logs whatever this
        returns, it never withholds or modifies the brief. Returns None if
        unconfigured or the call fails — never raises.
        """
        if not personal_data_policy.is_authorised_workload(BRIEF_WORKLOAD):
            return None
        if not MISTRAL_API_KEY or not MISTRAL_QA_AGENT_ID:
            return None
        if not _may_use_external(brief_text):
            log.info("[qa-validation] skipped: brief contains personal health content (local-only)")
            return None
        prompt = (
            f"{_SYSTEM_PROMPT}\n\n"
            "You are the QA Validation Officer. Review the finished brief below for one thing "
            "only: is any framing being forced onto content that doesn't warrant it (e.g. general "
            "world news given manufactured 'operational resilience', 'compliance', or 'third-party "
            "risk' language it doesn't actually have)? Reply in 1-2 sentences: either 'OK' with a "
            "short reason, or a specific concern. Do not rewrite the brief.\n\n"
            f"FINISHED BRIEF:\n{brief_text}"
        )
        try:
            return self._call_agent(
                stage="qa-validation",
                agent_id=MISTRAL_QA_AGENT_ID,
                agent_version=int(MISTRAL_QA_AGENT_VERSION),
                prompt=prompt,
            )
        except Exception as exc:  # noqa: BLE001 - optional advisory QA check, already logged; a check failing must not block the brief (caller treats None as 'no note')
            log.warning("[qa-validation] check failed: %s", exc)
            return None

    def check_risk_rating(self, brief_text: str, overall_risk: str) -> str | None:
        """
        2026-08-22: Risk & Challenge Officer, moved here from the narrative
        pipeline itself (see the comment in _mistral_pipeline for why —
        chaining it as another sequential re-compression stage before the
        Briefing Officer caused fabricated specifics). Reviews the FINISHED
        brief's risk rating adversarially — distinct from check_brief_quality
        above (framing/tone), this checks whether overall_risk is actually
        earned by the events. Non-blocking, log-only. Never raises.
        """
        if not personal_data_policy.is_authorised_workload(BRIEF_WORKLOAD):
            return None
        if not MISTRAL_API_KEY or not MISTRAL_CHALLENGE_AGENT_ID:
            return None
        if not _may_use_external(brief_text):
            log.info("[risk-challenge] skipped: brief contains personal health content (local-only)")
            return None
        prompt = (
            f"{_SYSTEM_PROMPT}\n\n"
            "You are the Risk & Challenge Officer. The finished brief below was rated "
            f"'{overall_risk}'. Is that earned by what's actually described, or overstated/"
            "understated? Reply in 1-2 sentences: either 'OK' with a short reason, or a specific "
            "concern. Do not rewrite the brief.\n\n"
            f"FINISHED BRIEF:\n{brief_text}"
        )
        try:
            return self._call_agent(
                stage="risk-challenge",
                agent_id=MISTRAL_CHALLENGE_AGENT_ID,
                agent_version=int(MISTRAL_CHALLENGE_AGENT_VERSION),
                prompt=prompt,
            )
        except Exception as exc:  # noqa: BLE001 - optional advisory risk-challenge check, already logged; a check failing must not block the brief
            log.warning("[risk-challenge] check failed: %s", exc)
            return None

    def generate(
        self, prompt: str, use_mistral_pipeline: bool = True, *, local_only: bool = False, cloud_eligible: bool = False
    ) -> tuple[str | None, str | None]:
        """
        Returns (text, provider_name) or (None, None) if all fail.
        Also sets self.last_usage (token counts + resolved model, where the
        winning provider's response exposed them) for callers that need it
        for cost-governance logging.

        local_only=True tries ONLY the local Ollama model (OLLAMA_MODEL at OLLAMA_BASE_URL): no
        Model Router (its intelligence-brief route is Gemini, cloud), no Gemini, no Mistral. Used
        where nothing may leave this host; on failure it returns (None, None), like any total failure.

        use_mistral_pipeline=False skips the 7-agent brief pipeline
        (~30-70s latency per call, see _mistral_pipeline) when Model Router
        is unavailable, falling straight through to Gemini/Mistral Small/
        Ollama instead (~2-3s each). The pipeline's research/challenge/
        briefing stages exist to produce a long-form narrative; a caller
        asking for a short structured response (e.g. IntelligenceAnalyst's
        10-dimension JSON scoring) gets nothing from them but a 13-14x
        latency spike, confirmed via the HQ Status Usage tab: 92 real
        signal-scoring calls fell through to this pipeline and averaged
        36.6s (p99 67s) vs ~2.6s for the same task on Gemini/Mistral Small.
        """
        self.last_usage = None
        providers = [
            ("model-router",            self._model_router),
            ("mistral-4stage-pipeline", self._mistral_pipeline),
            ("gemini-3.5-flash-lite",        self._gemini),
            ("mistral-small",           self._mistral),
            (OLLAMA_MODEL,              self._ollama),
        ]
        if not local_only and not personal_data_policy.is_authorised_workload(BRIEF_WORKLOAD):
            local_only = True
        if not local_only and not _may_use_external(prompt):
            log.warning("LLM prompt contains personal health content: routing local-only (no Model Router, Gemini or Mistral)")
            local_only = True
        if local_only:
            if not personal_data_policy.is_local_target(OLLAMA_BASE_URL, OLLAMA_MODEL):
                log.warning("LLM local-only request refused: the configured Ollama target is not local")
                return None, None
            providers = [(OLLAMA_MODEL, self._ollama)]
        elif not use_mistral_pipeline:
            providers = [(name, fn) for name, fn in providers if name != "mistral-4stage-pipeline"]
        if not local_only and cloud_eligible and _ollama_cloud_enabled():
            # Captain directive 7 Dec 2026: one cloud attempt per narrative job, no retries, no provider switching.
            # Failure goes straight to deterministic delivery (no other external provider, no local retry storm).
            try:
                result = self._ollama_cloud(prompt)
                if result:
                    log.info("LLM narrative generated via ollama-cloud")
                    return result, "ollama-cloud"
            except Exception as exc:  # noqa: BLE001 - one attempt; the failure is logged and deterministic delivery follows
                log.warning("LLM provider ollama-cloud failed: %s; deterministic fallback, no further providers", exc)
            log.warning("All LLM providers failed — narrative will be unavailable")
            return None, None

        for name, fn in providers:
            try:
                result = fn(prompt)
                if result:
                    log.info("LLM narrative generated via %s", name)
                    return result, name
            except Exception as exc:  # noqa: BLE001 - per-provider attempt inside a fallback chain — one provider failing must not abort the chain; already logged
                log.warning("LLM provider %s failed: %s", name, exc)

        log.warning("All LLM providers failed — narrative will be unavailable")
        return None, None

    # ─── Ollama Cloud via the model router (Captain directive 7 Dec 2026) ─────

    def _ollama_cloud(self, prompt: str) -> str | None:
        """One POST to the router's narrative route. The router owns the key, the spend ledger, the ceiling, the
        concurrency lock and the output check. Raises on any refusal or failure; never retries."""
        personal_data_policy.assert_authorised_workload(BRIEF_WORKLOAD)
        personal_data_policy.assert_may_leave_host(prompt, route="Ollama Cloud narrative")
        url = f"{MODEL_ROUTER_URL.rstrip('/')}/api/model/intelligence-narrative-cloud"
        body = json.dumps({"prompt": prompt, "workload": BRIEF_WORKLOAD}).encode()
        req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=170) as resp:  # nosec B310 - url built from MODEL_ROUTER_URL config constant, not user input
                data = json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"router refused ollama-cloud narrative (HTTP {exc.code})") from None
        except Exception as exc:  # noqa: BLE001 - reported by type only; no prompt or reply text in the log
            raise RuntimeError(f"router unavailable for ollama-cloud narrative ({type(exc).__name__})") from None
        text = (data.get("response") or "").strip()
        if not text:
            raise RuntimeError("router returned an empty ollama-cloud narrative")
        token_info = data.get("token_info") or {}
        self.last_usage = LLMCallResult(
            text=text,
            model=data.get("model") or "gpt-oss:20b",
            input_tokens=token_info.get("prompt_eval_count"),
            output_tokens=token_info.get("eval_count"),
        )
        return text

    # ─── Model Router (tier-0 — local, preferred) ────────────────────────────

    def _model_router(self, prompt: str) -> str | None:
        """
        Call Model Router :8891/api/model/intelligence-brief.
        Logs WARNING when falling through so the Captain can see local vs cloud usage.
        """
        personal_data_policy.assert_authorised_workload(BRIEF_WORKLOAD)
        personal_data_policy.assert_may_leave_host(prompt, route="Model Router (cloud)")
        url = f"{MODEL_ROUTER_URL.rstrip('/')}/api/model/intelligence-brief"
        body = json.dumps({"prompt": prompt}).encode()
        req = urllib.request.Request(
            url, data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:  # nosec B310 - url built from MODEL_ROUTER_URL config constant, not user input - reviewed 2026-09-12
                data = json.loads(resp.read())
        except Exception as exc:
            raise RuntimeError(f"Model Router unavailable: {exc}") from exc

        text = (data.get("response") or data.get("content") or "").strip()
        if not text:
            raise RuntimeError("Model Router returned an empty response")
        token_info = data.get("token_info") or {}
        self.last_usage = LLMCallResult(
            text=text,
            model=data.get("model") or "model-router",
            input_tokens=token_info.get("prompt_eval_count"),
            output_tokens=token_info.get("eval_count"),
        )
        return text

    # ─── 4-Stage Mistral Pipeline ─────────────────────────────────────────────

    def _mistral_pipeline(self, prompt: str) -> str | None:
        """
        Chains up to 7 Mistral agents (2026-08-22: expanded from 4 — CSD Unit,
        Engineering Officer, and Risk & Challenge Officer were provisioned in
        Mistral but never wired in). Each stage gets a fresh conversation.
        Every stage past Research Scout / Briefing Officer is optional and
        degrades gracefully — a stage failing or its agent id being unset
        just means the pipeline continues with the best output so far, never
        a hard failure. Order: CSD Unit -> Research Scout -> Engineering
        Officer (only if engineering-domain content is present) -> TAO ->
        Risk & Challenge Officer -> Summary Officer -> Briefing Officer.
        """
        if not MISTRAL_API_KEY:
            raise RuntimeError("MISTRAL_API_KEY not set")

        # Require at minimum the Research Scout + Briefing Officer
        if not MISTRAL_RESEARCH_AGENT_ID or not MISTRAL_BRIEFING_AGENT_ID:
            raise RuntimeError("MISTRAL_RESEARCH_AGENT_ID or MISTRAL_BRIEFING_AGENT_ID not configured")

        personal_data_policy.assert_authorised_workload(BRIEF_WORKLOAD)
        personal_data_policy.assert_may_leave_host(prompt, route="Mistral brief pipeline")
        log.info("[pipeline] Starting Mistral brief pipeline")

        # One client for the whole run instead of one per stage. mistralai's
        # sync client is an httpx.Client underneath, which is documented as
        # safe for concurrent requests from multiple threads — relied on
        # below where Stage 1 and Stage 1b run in parallel.
        from mistralai import Mistral
        client = Mistral(api_key=MISTRAL_API_KEY)

        # ── Stage 0: Cognitive Subspace Decomposition Unit (CSD) ─────────────
        # Pre-processing: frame the raw event dump into structured research
        # directives before the Research Scout sees it. Optional — the Scout
        # already handles a raw dump fine, this just gives it a better brief.
        research_input = prompt
        if MISTRAL_DECOMPOSITION_AGENT_ID:
            stage0_prompt = (
                f"{_SYSTEM_PROMPT}\n\n"
                "STAGE 0 — TASK DECOMPOSITION\n"
                "Break the following raw events into structured research directives — one per "
                "domain actually represented (world/OSINT news, health, engineering, operational "
                "resilience, learning, opportunities). Each directive should frame what the Research "
                "Scout should focus on for that domain.\n\n"
                f"{prompt}"
            )
            decomposed = self._call_agent(
                stage="stage0-decomposition",
                agent_id=MISTRAL_DECOMPOSITION_AGENT_ID,
                agent_version=int(MISTRAL_DECOMPOSITION_AGENT_VERSION),
                prompt=stage0_prompt,
                client=client,
            )
            if decomposed:
                log.info("[pipeline] Stage 0 (CSD) complete (%d chars)", len(decomposed))
                research_input = decomposed
            else:
                log.warning("[pipeline] Stage 0 (CSD) failed — continuing with raw event dump")

        # ── Stage 1: Research Scout (+ Stage 1b: Engineering Officer, in parallel) ──
        # Stage 1b consumes research_input — the same pre-Stage-1 text Stage 1
        # itself reads — not Stage 1's output, so the two have no data
        # dependency on each other; only the merge below needs both done.
        # Ran sequentially before, costing a full extra agent round-trip on
        # every run that touches engineering content for no reason.
        stage1_prompt = (
            f"{_SYSTEM_PROMPT}\n\n"
            "STAGE 1 — RESEARCH SYNTHESIS\n"
            "Review the following events and produce a structured research package. "
            "Identify what is happening, why it matters, and which events have the highest "
            "significance for Captain TJR across whichever domains are represented — world/OSINT "
            "news, health, engineering, operational resilience, learning, opportunities.\n\n"
            f"{research_input}"
        )

        # Only run Stage 1b when the input actually contains engineering-domain
        # content (daily_digest.py labels its section "Engineering:") — no
        # point spending a call framing an empty section.
        run_engineering = bool(MISTRAL_ENGINEERING_AGENT_ID) and "Engineering:" in prompt
        eng_take: str | None = None

        if run_engineering:
            stage1b_prompt = (
                f"{_SYSTEM_PROMPT}\n\n"
                "You are the Engineering Officer. The events below include an Engineering section. "
                "Write a short specialist take on the engineering-domain items only — what's "
                "happening and why it matters technically. This will be merged into the wider "
                "research package, not read standalone.\n\n"
                f"{research_input}"
            )
            with ThreadPoolExecutor(max_workers=2) as pool:
                research_future = pool.submit(
                    self._call_agent,
                    stage="stage1-research",
                    agent_id=MISTRAL_RESEARCH_AGENT_ID,
                    agent_version=int(MISTRAL_RESEARCH_AGENT_VERSION),
                    prompt=stage1_prompt,
                    client=client,
                )
                eng_future = pool.submit(
                    self._call_agent,
                    stage="stage1b-engineering",
                    agent_id=MISTRAL_ENGINEERING_AGENT_ID,
                    agent_version=int(MISTRAL_ENGINEERING_AGENT_VERSION),
                    prompt=stage1b_prompt,
                    client=client,
                )
                research_package = research_future.result()
                eng_take = eng_future.result()
        else:
            research_package = self._call_agent(
                stage="stage1-research",
                agent_id=MISTRAL_RESEARCH_AGENT_ID,
                agent_version=int(MISTRAL_RESEARCH_AGENT_VERSION),
                prompt=stage1_prompt,
                client=client,
            )

        if not research_package:
            raise RuntimeError("Stage 1 (Research Scout) returned no output")
        log.info("[pipeline] Stage 1 complete (%d chars)", len(research_package))

        if eng_take:
            log.info("[pipeline] Stage 1b (Engineering Officer) complete (%d chars)", len(eng_take))
            research_package = f"{research_package}\n\nENGINEERING OFFICER NOTES:\n{eng_take}"
        elif run_engineering:
            log.warning("[pipeline] Stage 1b (Engineering Officer) failed — continuing without it")

        # ── Stage 2: Tactical Analysis Officer (TAO) ─────────────────────────
        # Single agent combining challenge review + summary compression (web search OFF)
        tao_output = None
        if MISTRAL_TAO_AGENT_ID:
            stage2_prompt = (
                f"{_SYSTEM_PROMPT}\n\n"
                "You have received a research package from the Endeavour Research Scout. "
                "Apply your full tactical analysis protocol — challenge the findings, then compress.\n\n"
                f"RESEARCH PACKAGE:\n{research_package}"
            )
            tao_output = self._call_agent(
                stage="stage2-tao",
                agent_id=MISTRAL_TAO_AGENT_ID,
                agent_version=int(MISTRAL_TAO_AGENT_VERSION),
                prompt=stage2_prompt,
                client=client,
            )
            if tao_output:
                log.info("[pipeline] Stage 2 (TAO) complete (%d chars)", len(tao_output))
            else:
                log.warning("[pipeline] Stage 2 (TAO) failed — continuing with raw research package")

        # 2026-08-22: Risk & Challenge Officer and Summary Officer were tried
        # here as two more sequential re-compression stages after TAO
        # (TAO -> Challenge -> Summary -> Briefing). Isolated per-agent
        # testing showed every stage individually stayed faithful to its
        # input, but the CHAINED result fabricated specifics never present
        # anywhere in the source events ("850ms latency", "7,500-user
        # capacity", "Kubernetes clusters" — none of that was real). Root
        # cause: TAO already does "challenge + compress" as one designed
        # unit (see root .env's original comment — Challenge/Summary were
        # marked "not used in pipeline" for exactly this reason before
        # today). Re-summarizing an already-compressed, caveat-stripped
        # package twice more gives the final Briefing Officer a vaguer input
        # and more room to confabulate confident-sounding filler. Reverted
        # to TAO as the single compression checkpoint; Risk & Challenge
        # Officer is still used, just moved to a POST-generation check on
        # the finished brief (see check_brief_quality() below and
        # brief_generator.py) where it can only flag, never corrupt the
        # input to the stage that actually writes the brief. Summary
        # Officer is left configured but unused in this pipeline, same as
        # it was before this session — TAO already fills that role.
        briefing_input = tao_output if tao_output else research_package

        # 2026-08-23: this pipeline is shared by 6 different callers
        # (brief_generator.py, daily_digest.py, correlation_synthesis.py,
        # intelligence_analyst.py, core/health/weekly_synthesis.py,
        # core/health/narrative_intelligence.py — grep
        # `LLMProvider(` to confirm the current list), each of which builds
        # its OWN complete `prompt` already containing its own output-format
        # instructions (brief_generator.py asks for its ResilienceBrief JSON
        # schema; daily_digest.py asks for plain narrative paragraphs — see
        # each module's own prompt construction). Stage 4 used to hardcode
        # brief_generator's exact JSON schema unconditionally, a leftover
        # from before this module was "generalized from a banking/CPS230-
        # only frame" (see module docstring) to serve every other caller too
        # — so whenever Model Router failed and a non-brief_generator caller
        # fell through to this pipeline, Stage 4 forced the wrong output
        # shape onto it. Confirmed live 2026-08-23: a Model Router outage
        # made daily_digest.py's "TODAY, EXPLAINED" section render raw
        # ResilienceBrief JSON instead of a narrative, because
        # build_daily_digest() has no JSON-unwrap step (unlike
        # brief_generator.py, which does parse JSON out of its own result).
        # Fix: tell Stage 4 to match whatever format the ORIGINAL request
        # specifies, using the compressed package as source material, rather
        # than overriding with a hardcoded schema of its own. Still correct
        # for brief_generator.py (its own prompt already asks for that same
        # JSON) and now correct for every plain-text caller too.
        stage4_prompt = (
            f"{_SYSTEM_PROMPT}\n\n"
            "STAGE 3 — FINAL OUTPUT GENERATION\n"
            "You have received a compressed intelligence package, researched and analysed from the "
            "original request below. Using the compressed package as your factual source, produce the "
            "final output in EXACTLY the format the original request specifies — if it asks for JSON "
            "with specific keys, return that JSON with those exact keys and nothing else; if it asks "
            "for a plain narrative, return that plain narrative with no JSON wrapper. Do not default "
            "to a different format than what was actually requested.\n\n"
            f"ORIGINAL REQUEST:\n{prompt}\n\n"
            f"COMPRESSED INTELLIGENCE PACKAGE:\n{briefing_input}\n\n"
            "Only use information from the intelligence package and original request. Do not invent incidents."
        )
        briefing_output = self._call_agent(
            stage="stage4-briefing",
            agent_id=MISTRAL_BRIEFING_AGENT_ID,
            agent_version=int(MISTRAL_BRIEFING_AGENT_VERSION),
            prompt=stage4_prompt,
            client=client,
        )
        if not briefing_output:
            raise RuntimeError("Stage 4 (Briefing Officer) returned no output")

        log.info("[pipeline] Stage 3 (Briefing) complete (%d chars) — pipeline finished", len(briefing_output))
        # Token usage isn't captured per-stage across this up-to-7-agent
        # chain (the mistralai conversations SDK response isn't parsed for
        # it here) — record the model label with unknown (not zero) tokens
        # rather than silently reporting nothing.
        self.last_usage = LLMCallResult(text=briefing_output, model="mistral-4stage-pipeline")
        return briefing_output

    def _call_agent(
        self,
        stage: str,
        agent_id: str,
        agent_version: int,
        prompt: str,
        client: "Mistral | None" = None,
    ) -> str | None:
        """
        Call a Mistral agent via the conversations API.
        If the agent triggers web_search tool calls and returns no final message
        (conversations API returns intermediate state), fall back to calling
        mistral-small-latest directly via chat completions with the same prompt.

        client lets _mistral_pipeline share one client across its up-to-7
        stage calls instead of constructing a new one per stage; callers
        outside the pipeline (check_brief_quality/check_risk_rating, each a
        single one-off call) can omit it and get a fresh one as before.
        """
        # Existing cloud screening (health gate, input rail, redaction). Raises, so nothing is sent,
        # when content is blocked or the guard is unavailable. Only the screened text is used below.
        personal_data_policy.assert_authorised_workload(BRIEF_WORKLOAD)
        _, prompt = screen_outbound("", prompt)
        if client is None:
            from mistralai import Mistral
            client = Mistral(api_key=MISTRAL_API_KEY)

        for attempt in range(1, 3):
            try:
                response = client.beta.conversations.start(
                    agent_id=agent_id,
                    agent_version=agent_version,
                    inputs=[{"role": "user", "content": prompt}],
                    # Bounds a single stage so one stuck web_search tool call
                    # can't silently balloon the whole pipeline's latency —
                    # observed live latency for the entire multi-stage
                    # pipeline tops out around 70s (see HQ Status Usage tab
                    # data), so 45s is generous for any one stage.
                    timeout_ms=45_000,
                )
                text = self._extract_text(response)
                if text:
                    screen_inbound(text)
                    return text

                # Agent used tools but conversations API returned no final message.
                # Fall back to direct chat completions on the same underlying model.
                log.warning(
                    "[pipeline] %s returned no final message (tool calls pending) — "
                    "falling back to direct chat completions", stage
                )
                return self._call_mistral_direct(stage, prompt)

            except Exception as exc:  # noqa: BLE001 - per-attempt retry logic — the exception message is inspected for retryable error codes right below, not silently dropped
                exc_str = str(exc)
                retryable = any(c in exc_str for c in ("429", "503", "502", "500", "timeout"))
                if attempt == 1 and retryable:
                    log.warning("[pipeline] %s transient error, retrying: %s", stage, exc)
                    time.sleep(3)
                    continue
                log.warning("[pipeline] %s failed: %s", stage, exc)
                return None
        return None

    def _call_mistral_direct(self, stage: str, prompt: str) -> str | None:
        """Direct mistral-small-latest chat completions — used when conversations API stalls on tool calls.
        2026-08-22: this path has no search/tool access at all, but the
        agent it's replacing (e.g. Research Scout) may be built around an
        expectation of searched, verified specifics — confirmed live this
        session as the exact mechanism that produced fabricated statistics
        and a fake citation. The explicit no-search notice below is
        defense-in-depth alongside the equivalent instruction added to
        Research Scout's own system prompt on Mistral's console (v24)."""
        no_search_notice = (
            "\n\nNOTE: search is unavailable for this response — you are working from the input "
            "text only, with no ability to verify or look anything up. Do not invent statistics, "
            "percentages, dates, or specific facts (including ones that might be true from general "
            "knowledge) to fill gaps or match an expected format. State plainly that search was "
            "unavailable if relevant, and report only what is directly present in the input below."
        )
        try:
            body = json.dumps({
                "model": "mistral-small-latest",
                "messages": [
                    {"role": "system", "content": _SYSTEM_PROMPT + no_search_notice},
                    {"role": "user", "content": prompt},
                ],
                "max_tokens": 2048,
                "temperature": 0.3,
            }).encode()
            req = urllib.request.Request(
                "https://api.mistral.ai/v1/chat/completions",
                data=body,
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {MISTRAL_API_KEY}",
                },
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=30) as resp:  # nosec B310 - req.url is the hardcoded https://api.mistral.ai/v1/chat/completions literal, not user input - reviewed 2026-09-12
                data = json.loads(resp.read())
            text = data["choices"][0]["message"]["content"].strip()
            screen_inbound(text)
            log.info("[pipeline] %s direct completions fallback succeeded (%d chars)", stage, len(text))
            return text
        except Exception as exc:  # noqa: BLE001 - direct-completions fallback, already logged; caller treats None as 'pipeline unavailable'
            log.warning("[pipeline] %s direct completions fallback failed: %s", stage, exc)
            return None

    @staticmethod
    def _extract_text(response) -> str:
        """
        Extract assistant text from a Mistral ConversationResponse.

        Agents with web_search tools return multiple ToolExecutionEntry outputs
        before the final MessageOutputEntry. Skip tool entries (they have no
        'role' attribute) and return the first assistant message.
        """
        if hasattr(response, "outputs") and response.outputs:
            for entry in response.outputs:
                # ToolExecutionEntry and similar non-message types lack 'role'
                if getattr(entry, "role", None) != "assistant":
                    continue
                content = getattr(entry, "content", None)
                if not content:
                    continue
                if isinstance(content, list):
                    return "".join(
                        c.text if hasattr(c, "text") else str(c)
                        for c in content
                    ).strip()
                return str(content).strip()
        return ""

    # ─── Gemini 2.5 Flash ─────────────────────────────────────────────────────

    def _gemini(self, prompt: str) -> str | None:
        personal_data_policy.assert_authorised_workload(BRIEF_WORKLOAD)
        personal_data_policy.assert_may_leave_host(prompt, route="Gemini")
        result = call_gemini(
            _SYSTEM_PROMPT, prompt,
            api_key=GEMINI_API_KEY, max_output_tokens=2048, temperature=0.3, timeout=30,
        )
        self.last_usage = result
        return result.text

    # ─── Mistral Small ────────────────────────────────────────────────────────

    def _mistral(self, prompt: str) -> str | None:
        personal_data_policy.assert_authorised_workload(BRIEF_WORKLOAD)
        personal_data_policy.assert_may_leave_host(prompt, route="Mistral Small")
        result = call_mistral(
            _SYSTEM_PROMPT, prompt,
            api_key=MISTRAL_API_KEY, max_tokens=2048, temperature=0.3, timeout=30,
        )
        self.last_usage = result
        return result.text

    # ─── Ollama ───────────────────────────────────────────────────────────────

    def _ollama(self, prompt: str) -> str | None:
        # 8 Dec 2026: budget and length are deployment settings, not code. Defaults keep the 60 s behaviour; a longer
        # envelope is a Principal decision on measured evidence (qwen3:8b, 6 threads: ~6.5 min warm for a brief).
        result = call_ollama(
            _SYSTEM_PROMPT, prompt,
            base_url=OLLAMA_BASE_URL, model=OLLAMA_MODEL,
            temperature=0.3, num_predict=_env_int("LOCAL_NARRATIVE_MAX_TOKENS", 300),
            timeout=_env_int("LOCAL_NARRATIVE_TIMEOUT_S", 60), keep_alive="15m",
            cooldown=True,   # a timed-out narrative makes the next one in this cycle skip at once: one budget at most
        )
        self.last_usage = result
        return result.text
