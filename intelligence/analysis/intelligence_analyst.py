"""
Intelligence Analyst — Phase A Stages 8–9 (relevance + 10-dimension scoring).

Scores a signal across 10 operational-resilience dimensions (1–5 each, total
0–50) and derives a HIGH/MEDIUM/LOW risk rating. Two paths, mirroring the rest of
the pipeline's local-first + graceful-degradation design:

  * LLM path      — reuses the SHARED LLMProvider chain (model-router → Mistral →
                    Gemini → Ollama). No parallel Mistral client.
  * Heuristic path — deterministic, rule-based scoring derived from the fields the
                    rule-based classifier already produced (event_type, geography,
                    customer_impact, banking_relevance, cps230_relevance,
                    dependency_risk, operational_relevance). Used when the LLM
                    returns nothing or unparseable output, so a signal is ALWAYS
                    scored — the same guarantee ranker.py relies on.

The Analyst never raises; on any failure it falls back to the heuristic.
"""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, ClassVar

from intelligence import attribution

log = logging.getLogger(__name__)

_SCORING_VERSION = 1  # bump on prompt/heuristic changes that affect score comparability

DIMENSIONS: tuple[str, ...] = (
    "criticality",           # Was an essential service unavailable?
    "scale",                 # How many customers / regions affected?
    "duration",              # How long did the disruption persist?
    "customer_harm",         # Financial loss, access impairment, safety risk?
    "systemic_relevance",    # Could it spread to other institutions?
    "dependency_risk",       # Did it expose dependency concentration?
    "regulatory_relevance",  # Affects CPS 230 / regulatory expectations?
    "learning_value",        # Is there a meaningful lesson for us?
    "australian_relevance",  # Directly relevant to Australian operations?
    "forward_significance",  # Indicates a developing future risk?
)

_MIN, _MAX = 1, 5
_HIGH_THRESHOLD = 40  # total_score >= 40 -> HIGH
_MEDIUM_THRESHOLD = 32  # total_score >= 32 -> MEDIUM

_SYSTEM_PROMPT = (
    "You are the Intelligence Analyst for USS Endeavour's Operational Resilience "
    "Intelligence team. Assess an incident's relevance to operational resilience and "
    "score it across 10 dimensions (1-5 each). Score on OPERATIONAL IMPACT, not media "
    "volume. Never invent facts; if a dimension is unknown, score it 3 (neutral)."
)


def risk_rating_for(total_score: float) -> str:
    """Map a 0–50 total score to a HIGH/MEDIUM/LOW rating."""
    if total_score >= _HIGH_THRESHOLD:
        return "HIGH"
    if total_score >= _MEDIUM_THRESHOLD:
        return "MEDIUM"
    return "LOW"


@dataclass
class SignalScore:
    """Result of scoring one signal."""

    score_breakdown: dict[str, int]
    total_score: int
    relevance_score: float          # 1.0–5.0 overall (total / 10, clamped)
    risk_rating: str                # HIGH | MEDIUM | LOW
    method: str                     # 'llm' | 'heuristic'
    provider: str | None = None  # LLM provider name when method == 'llm'
    model_name: str | None = None    # resolved model, when method == 'llm'
    input_tokens: int | None = None  # when the provider's response reported it
    output_tokens: int | None = None
    notes: dict[str, Any] = field(default_factory=dict)

    def as_event_columns(self) -> dict[str, Any]:
        """Column updates for intelligence_events (migration 0077)."""
        return {
            "score_breakdown": self.score_breakdown,
            "rank_score": float(self.total_score),  # existing column, reused
            "relevance_score": self.relevance_score,
            "risk_rating": self.risk_rating,
            "signal_status": "SCORED",
        }


@dataclass
class DualPathScoringResult:
    """Issue 14 shadow-mode result: both scoring paths + Issue 20 provenance."""

    heuristic: SignalScore
    llm: SignalScore | None
    agree: bool | None           # risk_rating agreement, None if LLM path didn't run
    provenance: dict[str, Any]


def _clamp(value: Any) -> int:
    """Coerce a model/heuristic value to an int in [1, 5]; default 3 on garbage."""
    try:
        v = round(float(value))
    except (TypeError, ValueError):
        return 3
    return max(_MIN, min(_MAX, v))


def _downgrade_if_resolved(score: SignalScore, signal: dict) -> SignalScore:
    """2026-09-02 (Platform Health investigation): the 10-dimension score is
    computed once, at ingestion time, from event characteristics — nothing in
    it reads whether the source feed has since marked the incident closed.
    A route-leak scored HIGH on criticality/scale stays HIGH in every later
    brief even after Cloudflare's own feed says "resolved". Cap resolved
    incidents to MEDIUM (still worth a mention, no longer red-alert urgent)
    rather than re-running the whole scorer."""
    from intelligence.classification.classifier import is_resolved_incident

    if score.risk_rating != "HIGH":
        return score
    if not is_resolved_incident(signal.get("title"), signal.get("summary")):
        return score
    score.risk_rating = "MEDIUM"
    score.notes = {**score.notes, "downgraded_from": "HIGH", "downgrade_reason": "resolved_incident"}
    return score


def _finalise(
    breakdown: dict[str, int], method: str, provider=None, notes=None,
    model_name=None, input_tokens=None, output_tokens=None,
) -> SignalScore:
    clean = {dim: _clamp(breakdown.get(dim, 3)) for dim in DIMENSIONS}
    total = sum(clean.values())
    relevance = round(max(1.0, min(5.0, total / 10.0)), 1)
    return SignalScore(
        score_breakdown=clean,
        total_score=total,
        relevance_score=relevance,
        risk_rating=risk_rating_for(total),
        method=method,
        provider=provider,
        model_name=model_name,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        notes=notes or {},
    )


class IntelligenceAnalyst:
    """10-dimension scorer over the shared LLM provider chain, with heuristic fallback."""

    def __init__(
        self,
        llm_provider: Any | None = None,
        use_llm: bool = True,
        shadow_mode: bool = False,
        cost_governor: Any | None = None,
    ):
        # Lazy default so importing this module never requires network/config.
        # use_llm=False forces the deterministic heuristic path — used by batch
        # jobs (daily collection) that must not fire an LLM call per signal.
        self._llm = llm_provider
        self._llm_attempted = llm_provider is not None
        self._use_llm = use_llm
        # Issue 14: shadow mode runs both paths via score_dual_path(), heuristic
        # stays authoritative. Issue 21: cost_governor gates/logs the LLM calls
        # shadow mode fires (batch jobs would otherwise call an LLM per signal
        # with no ceiling).
        self._shadow_mode = shadow_mode
        self._cost_governor = cost_governor

    def _get_llm(self):
        if not self._llm_attempted:
            self._llm_attempted = True
            try:
                from intelligence.brief.llm_provider import LLMProvider
                self._llm = LLMProvider()
            except Exception as exc:  # pragma: no cover  # noqa: BLE001 - optional LLM-provider init; already logged, caller falls back to the deterministic heuristic path
                log.warning("IntelligenceAnalyst: LLMProvider unavailable (%s)", exc)
                self._llm = None
        return self._llm

    # ── Public API ────────────────────────────────────────────────────────────
    def score_signal(self, signal: dict) -> SignalScore:
        """Score a signal dict. Falls back to heuristic on any LLM failure."""
        if self._use_llm:
            llm_result = self._score_via_llm(signal)
            if llm_result is not None:
                return _downgrade_if_resolved(llm_result, signal)
        return _downgrade_if_resolved(self._heuristic_score(signal), signal)

    def score_event(self, event: Any) -> SignalScore:
        """Score a ClassifiedEvent/RankedEvent by adapting it to a signal dict."""
        signal = {
            "title": getattr(event, "raw_title", ""),
            "summary": attribution.prompt_summary(getattr(event, "source_name", None), getattr(event, "raw_summary", "") or ""),
            "sector": getattr(event, "sector", ""),
            "event_type": getattr(event, "event_type", ""),
            "geography": getattr(event, "geography", ""),
            "customer_impact": getattr(event, "customer_impact", "low"),
            "banking_relevance": getattr(event, "banking_relevance", "low"),
            "cps230_relevance": getattr(event, "cps230_relevance", False),
            "dependency_risk": getattr(event, "dependency_risk", False),
            "operational_relevance": getattr(event, "operational_relevance", 0.0),
        }
        return self.score_signal(signal)

    # ── Shadow mode (Issue 14 + 20 + 21) ─────────────────────────────────────
    def score_dual_path(
        self, signal: dict, event_id: str | None = None,
        task_type: str = "signal-scoring",
    ) -> DualPathScoringResult:
        """Score a signal via both paths. Heuristic is always authoritative;
        the LLM path is collected for Issue 15 comparison and never returned
        to callers as the scored result. Never raises — LLM failures degrade
        to llm=None, matching score_signal's own fallback guarantee."""
        heuristic = _downgrade_if_resolved(self._heuristic_score(signal), signal)
        heuristic_scored_at = datetime.now(timezone.utc).isoformat()

        llm_result: SignalScore | None = None
        llm_scored_at: str | None = None
        notes: dict[str, Any] = {}

        check = self._cost_governor.can_call_llm(task_type) if self._cost_governor else None
        if check is not None and not check.allowed:
            notes["llm_skipped_reason"] = check.reason
        else:
            start = time.monotonic()
            try:
                llm_result = self._score_via_llm(signal)
                if llm_result is not None:
                    llm_result = _downgrade_if_resolved(llm_result, signal)
            except Exception as exc:  # pragma: no cover — _score_via_llm already guards this  # noqa: BLE001 - already logged into notes['llm_error'] — surfaced to the caller's scoring result, not swallowed
                notes["llm_error"] = str(exc)
            latency_ms = int((time.monotonic() - start) * 1000)

            if self._cost_governor:
                self._cost_governor.log_call(
                    task_type=task_type,
                    provider=(llm_result.provider if llm_result else "unknown"),
                    model_name=llm_result.model_name if llm_result else None,
                    input_tokens=llm_result.input_tokens if llm_result else None,
                    output_tokens=llm_result.output_tokens if llm_result else None,
                    latency_ms=latency_ms,
                    success=llm_result is not None,
                    failure_reason=None if llm_result else "no_llm_result_or_unparseable",
                    event_id=event_id,
                )

        if llm_result is not None:
            llm_scored_at = datetime.now(timezone.utc).isoformat()

        agree = (heuristic.risk_rating == llm_result.risk_rating) if llm_result else None

        provenance = {
            "heuristic_scored_at": heuristic_scored_at,
            "llm_scored_at": llm_scored_at,
            "llm_agree_with_heuristic": agree,
            "scoring_version": _SCORING_VERSION,
            "notes": notes,
        }
        return DualPathScoringResult(
            heuristic=heuristic, llm=llm_result, agree=agree, provenance=provenance,
        )

    # ── LLM path ──────────────────────────────────────────────────────────────
    def _build_prompt(self, signal: dict) -> str:
        dims = "\n".join(f"  - {d}" for d in DIMENSIONS)
        return (
            f"{_SYSTEM_PROMPT}\n\n"
            f"Signal:\n"
            f"  title: {signal.get('title', '')}\n"
            f"  summary: {signal.get('summary', '')}\n"
            f"  sector: {signal.get('sector', '')}\n"
            f"  event_type: {signal.get('event_type', '')}\n"
            f"  services_affected: {signal.get('services_affected', '')}\n"
            f"  customers_affected: {signal.get('customers_affected', '')}\n"
            f"  source_tier: {signal.get('source_tier', '')}\n\n"
            f"Score these 10 dimensions (integer 1-5 each):\n{dims}\n\n"
            'Return ONLY JSON: {"score_breakdown": {"criticality": N, ...all 10...}}'
        )

    def _score_via_llm(self, signal: dict) -> SignalScore | None:
        llm = self._get_llm()
        if llm is None:
            return None
        try:
            # use_mistral_pipeline=False: this is a short structured-JSON
            # scoring call, not a narrative — the 7-agent brief pipeline
            # (~30-70s) has nothing to offer it over Gemini/Mistral Small
            # (~2-3s) and was confirmed live as a 13-14x latency spike for
            # zero quality benefit on this task (HQ Status Usage tab data).
            raw, provider = llm.generate(self._build_prompt(signal), use_mistral_pipeline=False)
        except Exception as exc:  # noqa: BLE001 - best-effort LLM generate call, already logged; caller falls back to the heuristic path per the returned None
            log.warning("IntelligenceAnalyst: LLM generate failed (%s)", exc)
            return None
        if not raw:
            return None
        breakdown = self._parse_breakdown(raw)
        if breakdown is None:
            log.info("IntelligenceAnalyst: unparseable LLM scoring output; using heuristic")
            return None
        usage = getattr(llm, "last_usage", None)
        return _finalise(
            breakdown, method="llm", provider=provider,
            model_name=usage.model if usage else None,
            input_tokens=usage.input_tokens if usage else None,
            output_tokens=usage.output_tokens if usage else None,
        )

    @staticmethod
    def _parse_breakdown(raw: str) -> dict[str, int] | None:
        """Extract a score_breakdown mapping from raw LLM text."""
        match = re.search(r"\{.*\}", raw, re.DOTALL)
        if not match:
            return None
        try:
            data = json.loads(match.group())
        except (json.JSONDecodeError, ValueError):
            return None
        breakdown = data.get("score_breakdown", data)  # tolerate flat objects
        if not isinstance(breakdown, dict):
            return None
        # Require at least half the dimensions present to trust the LLM output.
        present = sum(1 for d in DIMENSIONS if d in breakdown)
        if present < len(DIMENSIONS) // 2:
            return None
        return breakdown

    # ── Heuristic path (deterministic, never fails) ──────────────────────────
    _IMPACT: ClassVar[dict] = {"low": 2, "medium": 3, "high": 5, "": 2, None: 2}
    _ESSENTIAL_EVENTS: ClassVar[set[str]] = {
        "telecom_outage", "payments_disruption", "energy_disruption",
        "technology_outage", "cyber", "transport_disruption",
    }

    def _heuristic_score(self, signal: dict) -> SignalScore:
        et = (signal.get("event_type") or "").lower()
        geo = (signal.get("geography") or "").upper()
        cust = (signal.get("customer_impact") or "low").lower()
        bank = (signal.get("banking_relevance") or "low").lower()
        cps230 = bool(signal.get("cps230_relevance"))
        dep = bool(signal.get("dependency_risk"))
        op = float(signal.get("operational_relevance") or 0.0)

        cust_s = self._IMPACT.get(cust, 2)
        bank_s = self._IMPACT.get(bank, 2)
        op_s = _clamp(1 + op * 4)  # 0.0–1.0 -> 1–5

        breakdown = {
            "criticality": 5 if et in self._ESSENTIAL_EVENTS else _clamp(2 + cust_s * 0.5),
            "scale": cust_s if geo in ("GLOBAL", "APAC") else _clamp(cust_s - 1),
            "duration": 3,  # rarely known at scoring time -> neutral
            "customer_harm": cust_s,
            "systemic_relevance": 5 if dep else _clamp(2 + bank_s * 0.5),
            "dependency_risk": 5 if dep else 2,
            "regulatory_relevance": 5 if cps230 else (4 if et == "regulatory" else 2),
            "learning_value": op_s,
            "australian_relevance": 5 if geo == "AU" else (3 if geo == "APAC" else 2),
            "forward_significance": _clamp(1 + op * 4),
        }
        return _finalise(
            breakdown, method="heuristic",
            notes={"reason": "llm_unavailable_or_unparseable"},
        )
