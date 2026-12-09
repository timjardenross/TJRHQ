from __future__ import annotations

import importlib.util
import json
import logging
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

log = logging.getLogger(__name__)

DEFAULT_PROVIDER = "auto"
DEFAULT_MODEL_ROUTER_URL = "http://127.0.0.1:8891"
DEFAULT_OLLAMA_BASE_URL = "http://localhost:11434"
DEFAULT_OLLAMA_MODEL = "qwen3:8b"
DEFAULT_ENGINEER_MODEL = "deepseek-coder:6.7b"
DEFAULT_REASONING_MODEL = "deepseek-r1:14b"
DEFAULT_FAST_MODEL = "gemma3"
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
DEFAULT_TIMEOUT_SECONDS = 20
EMBEDDING_MODEL_ENV = "OLLAMA_EMBEDDING_MODEL"


class LLMUnavailableError(RuntimeError):
    pass


def get_llm_provider() -> str:
    provider = os.getenv("LLM_PROVIDER", DEFAULT_PROVIDER).lower().strip()
    if provider not in {"auto", "router", "ollama", "gemini"}:
        return DEFAULT_PROVIDER
    return provider


def get_model_router_url() -> str:
    return os.getenv("MODEL_ROUTER_URL", DEFAULT_MODEL_ROUTER_URL).rstrip("/")


def get_ollama_base_url() -> str:
    return os.getenv("OLLAMA_BASE_URL", DEFAULT_OLLAMA_BASE_URL).rstrip("/")


def get_ollama_model() -> str:
    return os.getenv("OLLAMA_MODEL") or os.getenv("OLLAMA_COMMANDER_MODEL", DEFAULT_OLLAMA_MODEL)


def get_commander_model() -> str:
    return os.getenv("OLLAMA_COMMANDER_MODEL") or os.getenv("OLLAMA_MODEL", DEFAULT_OLLAMA_MODEL)


def get_engineer_model() -> str:
    return os.getenv("OLLAMA_ENGINEER_MODEL", DEFAULT_ENGINEER_MODEL)


def get_reasoning_model() -> str:
    return os.getenv("OLLAMA_REASONING_MODEL", DEFAULT_REASONING_MODEL)


def get_fast_model() -> str:
    return os.getenv("OLLAMA_FAST_MODEL", DEFAULT_FAST_MODEL)


def get_timeout_seconds() -> int:
    raw_value = os.getenv("LLM_TIMEOUT_SECONDS", str(DEFAULT_TIMEOUT_SECONDS))
    try:
        return max(1, int(raw_value))
    except ValueError:
        return DEFAULT_TIMEOUT_SECONDS


def is_ollama_available() -> bool:
    try:
        request = urllib.request.Request(
            f"{get_ollama_base_url()}/api/tags",
            method="GET",
        )
        with urllib.request.urlopen(request, timeout=60) as response:  # nosec B310 - url built from OLLAMA_BASE_URL env var (internal router base), not user input - reviewed 2026-09-12
            return 200 <= response.status < 300
    except Exception as exc:  # noqa: BLE001 - ollama health probe, unreachable is a normal "unavailable" outcome
        log.debug("[llm] Ollama availability probe failed: %s", exc)
        return False


def is_router_available() -> bool:
    try:
        req = urllib.request.Request(
            f"{get_model_router_url()}/health",
            method="GET",
        )
        with urllib.request.urlopen(req, timeout=3) as resp:  # nosec B310 - url built from MODEL_ROUTER_URL env var (internal router base), not user input - reviewed 2026-09-12
            return 200 <= resp.status < 300
    except Exception as exc:  # noqa: BLE001 - model router health probe, unreachable is a normal "unavailable" outcome
        log.debug("[llm] Model router availability probe failed: %s", exc)
        return False


def is_llm_configured() -> bool:
    return is_llm_available()


def is_llm_available() -> bool:
    provider = get_llm_provider()
    if provider == "router":
        return is_router_available()
    if provider == "ollama":
        return is_ollama_available()
    if provider == "gemini":
        return is_gemini_available()
    return is_router_available() or is_ollama_available() or is_gemini_available()


def _router_endpoint_for_specialists(
    specialists: list[str] | None,
    user_text: str,
    priority: str,
) -> str:
    text = (user_text or "").lower()
    specialist_set = set(specialists or [])

    if "Research Officer" in specialist_set or any(
        m in text for m in ["discovery", "deep analysis", "trade-off", "tradeoff", "strategic analysis"]
    ):
        return "escalate"

    if "Chief Engineer" in specialist_set or "Coder Agent" in specialist_set or any(
        m in text for m in ["code review", "architecture review", "repository analysis", "technical implementation"]
    ):
        return "engineering-review"

    return "xo-response"


def generate_with_router(
    prompt: str,
    system_prompt: str | None = None,
    specialists: list[str] | None = None,
    priority: str = "",
) -> str:
    endpoint = _router_endpoint_for_specialists(specialists, prompt, priority)
    payload: dict = {"prompt": prompt}
    if system_prompt:
        payload["system_prompt"] = system_prompt

    req = urllib.request.Request(
        f"{get_model_router_url()}/api/model/{endpoint}",
        data=json.dumps(payload).encode(),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=get_timeout_seconds()) as resp:  # nosec B310 - url built from MODEL_ROUTER_URL env var plus a fixed endpoint name from _router_endpoint_for_specialists's own literal return values, not user input - reviewed 2026-09-12
            body = json.loads(resp.read().decode())
        content = (body.get("response") or body.get("content") or "").strip()
    except Exception as error:
        raise LLMUnavailableError(f"Model Router unavailable: {type(error).__name__}") from error

    if not content:
        raise LLMUnavailableError("Model Router returned an empty response.")
    return content


def select_ollama_model(
    specialists: list[str] | None = None,
    user_text: str = "",
    priority: str = "",
) -> str:
    text = user_text.lower()
    specialist_set = set(specialists or [])

    if "Research Officer" in specialist_set or any(
        marker in text for marker in ["discovery", "deep analysis", "trade-off", "tradeoff", "strategic analysis"]
    ):
        return get_reasoning_model()

    if "Chief Engineer" in specialist_set or "Coder Agent" in specialist_set or any(
        marker in text for marker in ["code review", "architecture review", "repository analysis", "technical implementation"]
    ):
        return get_engineer_model()

    if "low priority" in text or priority.lower().startswith("p4"):
        return get_fast_model()

    return get_commander_model()


def ollama_model_fallback_chain(selected_model: str) -> list[str]:
    models = [selected_model, get_commander_model(), get_fast_model()]
    embedding_model = os.getenv(EMBEDDING_MODEL_ENV, "")
    deduped = []
    for model in models:
        if model and model != embedding_model and model not in deduped:
            deduped.append(model)
    return deduped


_direct_call_logger = None


def _log_direct_call(**fields) -> None:
    """Best-effort: record a direct Ollama request in the router's call_log.jsonl.

    core/llm/call_log.py is loaded by file path so this works whatever sys.path the
    caller has. Any failure is logged at debug level and dropped: logging must never
    break an LLM call.
    """
    global _direct_call_logger
    try:
        if _direct_call_logger is None:
            path = Path(__file__).resolve().parent.parent / "core" / "llm" / "call_log.py"
            spec = importlib.util.spec_from_file_location("_starship_call_log", path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            _direct_call_logger = module.log_direct_call
        _direct_call_logger(**fields)
    except Exception:
        logging.getLogger(__name__).debug("direct call log unavailable", exc_info=True)


def generate_with_ollama(prompt: str, system_prompt: str | None = None, model: str | None = None) -> str:
    messages = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": prompt})

    # 8 Dec 2026 (E2): these callers handle private operational records, so local execution is verified on every call,
    # not only when PDB_P3_CLOSE_BYPASSES is set. Fails closed: an unverifiable target is refused.
    try:
        from core.security import personal_data_policy
    except ImportError:  # platform-runtime may run with only its own directory on sys.path
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from core.security import personal_data_policy
    if not personal_data_policy.is_local_target(get_ollama_base_url(), model or get_ollama_model()):
        if os.environ.get("PDB_P3_CLOSE_BYPASSES", "").strip().lower() in ("1", "true", "yes", "on"):
            raise LLMUnavailableError("paid authority: refused, a cloud model has no spend control here")   # P3 contract unchanged
        raise LLMUnavailableError("refused: the configured Ollama target is not verified local execution")

    payload = {
        "model": model or get_ollama_model(),
        "messages": messages,
        "stream": False,
    }
    request = urllib.request.Request(
        f"{get_ollama_base_url()}/api/chat",
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json"},
    )

    started = time.monotonic()
    prompt_len = sum(len(m["content"]) for m in messages)
    try:
        with urllib.request.urlopen(request, timeout=get_timeout_seconds()) as response:  # nosec B310 - url built from OLLAMA_BASE_URL env var (internal router base), not user input - reviewed 2026-09-12
            body = json.loads(response.read().decode("utf-8"))
    except Exception as error:
        _log_direct_call(model=payload["model"], duration_ms=int((time.monotonic() - started) * 1000),
                         success=False, prompt_len=prompt_len, error=type(error).__name__,
                         task_type="direct-ollama-chat")
        raise LLMUnavailableError(f"Ollama unavailable: {type(error).__name__}") from error

    content = (body.get("message") or {}).get("content", "")
    _log_direct_call(model=payload["model"], duration_ms=int((time.monotonic() - started) * 1000),
                     success=bool(content.strip()), prompt_len=prompt_len, response_len=len(content.strip()),
                     prompt_eval_count=body.get("prompt_eval_count"), eval_count=body.get("eval_count"),
                     error=None if content.strip() else "empty response", task_type="direct-ollama-chat")
    if not content.strip():
        raise LLMUnavailableError("Ollama returned an empty response.")
    return content.strip()


def generate_response(
    prompt: str,
    system_prompt: str | None = None,
    context: str | None = None,
    specialists: list[str] | None = None,
    priority: str = "",
) -> str:
    full_system_prompt = system_prompt or context or ""
    success, response = try_generate_response(
        prompt=prompt,
        system_prompt=full_system_prompt,
        specialists=specialists,
        priority=priority,
    )
    if success:
        return response
    return deterministic_fallback(reason=response)


def try_generate_response(
    prompt: str,
    system_prompt: str | None = None,
    specialists: list[str] | None = None,
    priority: str = "",
) -> tuple[bool, str]:
    provider = get_llm_provider()
    attempted: list[str] = []
    router_reason = ""

    # Model Router — tier-0 primary gateway. All calls go here first in auto/router mode.
    if provider in {"auto", "router"}:
        attempted.append("router")
        try:
            return True, generate_with_router(
                prompt=prompt,
                system_prompt=system_prompt,
                specialists=specialists,
                priority=priority,
            )
        except LLMUnavailableError as error:
            if provider == "router":
                return False, str(error)
            router_reason = str(error)

    # Gemini — cloud overflow when router is unavailable.
    gemini_reason = ""
    if provider in {"auto", "gemini"}:
        attempted.append("gemini")
        try:
            return True, generate_with_gemini(prompt=prompt, system_prompt=system_prompt)
        except LLMUnavailableError as error:
            if provider == "gemini":
                return False, str(error)
            gemini_reason = str(error)

    # Ollama — local fallback of last resort.
    if provider in {"auto", "ollama"}:
        selected_model = select_ollama_model(specialists=specialists, user_text=prompt, priority=priority)
        ollama_errors = []
        for model in ollama_model_fallback_chain(selected_model):
            attempted.append(f"ollama:{model}")
            try:
                return True, generate_with_ollama(prompt=prompt, system_prompt=system_prompt, model=model)
            except LLMUnavailableError as error:
                ollama_errors.append(f"{model}: {error}")
        if provider == "ollama":
            return False, "; ".join(ollama_errors)
        ollama_reason = "; ".join(ollama_errors)
    else:
        ollama_reason = ""

    reasons = "; ".join(r for r in [router_reason, gemini_reason, ollama_reason] if r)
    attempted_text = ", ".join(attempted) or "none"
    return False, reasons or f"No configured provider succeeded. Attempted: {attempted_text}."


def deterministic_fallback(reason: str) -> str:
    return "\n".join([
        "# COMMANDER RUNTIME RESPONSE",
        "",
        "Commander received the request, but live LLM synthesis is not available.",
        "",
        "The request can still be routed through deterministic Commander paths.",
        "",
        f"Runtime reason: {reason}.",
    ])


def ask_commander(system_prompt: str, user_prompt: str) -> str:
    success, response = try_generate_response(prompt=user_prompt, system_prompt=system_prompt)
    if not success:
        raise LLMUnavailableError(response)
    return response


def ask_commander_safe(system_prompt: str, user_prompt: str) -> tuple[bool, str]:
    try:
        return True, ask_commander(system_prompt=system_prompt, user_prompt=user_prompt)
    except LLMUnavailableError as error:
        return False, str(error)
    except Exception as error:  # noqa: BLE001 - best-effort commander call, failure surfaced to caller as (False, reason)
        log.debug("[llm] ask_commander_safe failed: %s", error)
        return False, f"{type(error).__name__}"


def ask_commander_with_sources(system_prompt: str, user_prompt: str) -> str:
    return ask_commander(system_prompt=system_prompt, user_prompt=user_prompt)


def ask_commander_for_specialists(
    system_prompt: str,
    user_prompt: str,
    specialists: list[str] | None = None,
    priority: str = "",
) -> tuple[bool, str]:
    try:
        return True, ask_commander_with_specialists(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            specialists=specialists,
            priority=priority,
        )
    except LLMUnavailableError as error:
        return False, str(error)
    except Exception as error:  # noqa: BLE001 - best-effort specialist commander call, failure surfaced to caller as (False, reason)
        log.debug("[llm] ask_commander_for_specialists failed: %s", error)
        return False, f"{type(error).__name__}"


def ask_commander_with_specialists(
    system_prompt: str,
    user_prompt: str,
    specialists: list[str] | None = None,
    priority: str = "",
) -> str:
    success, response = try_generate_response(
        prompt=user_prompt,
        system_prompt=system_prompt,
        specialists=specialists,
        priority=priority,
    )
    if not success:
        raise LLMUnavailableError(response)
    return response


# ── Google AI (Gemini) ────────────────────────────────────────────────────────

def get_gemini_model() -> str:
    return os.getenv("GEMINI_MODEL", DEFAULT_GEMINI_MODEL)


def is_gemini_available() -> bool:
    return bool(os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY"))


def generate_with_gemini(prompt: str, system_prompt: str | None = None, model: str | None = None) -> str:
    """Generate via Google AI (Gemini) REST API. Raises LLMUnavailableError on failure.

    R5: this path has no redaction guard, so personal health content is refused here (default
    deny; HEALTH_LLM_EXTERNAL_ALLOWED=1 is the only override)."""
    try:
        from core.security import personal_data_policy
    except ImportError:  # platform-runtime may run with only its own directory on sys.path
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from core.security import personal_data_policy
    try:
        personal_data_policy.assert_may_leave_host(prompt, system_prompt or "", route="direct Gemini")
    except personal_data_policy.PersonalDataBlockedError as exc:
        raise LLMUnavailableError(str(exc)) from exc
    from core.llm import paid_policy

    if paid_policy.required():          # unaccounted direct path: the caller falls through to the local model
        raise LLMUnavailableError("paid authority: refused, direct Gemini holds none")
    api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not api_key:
        raise LLMUnavailableError("Google AI (Gemini) credentials are not configured.")
    model = model or get_gemini_model()
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model}:generateContent?key={api_key}"
    )
    payload: dict = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"maxOutputTokens": 2048, "temperature": 0.3},
    }
    if system_prompt:
        payload["system_instruction"] = {"parts": [{"text": system_prompt}]}
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=get_timeout_seconds()) as response:  # nosec B310 - url is the fixed generativelanguage.googleapis.com host with a fixed default model name and the API key, never user input - reviewed 2026-09-12
            body = json.loads(response.read().decode("utf-8"))
    except urllib.error.URLError as error:
        raise LLMUnavailableError(f"Gemini unavailable: {type(error).__name__}") from error
    except Exception as error:
        raise LLMUnavailableError(f"Gemini unavailable: {type(error).__name__}") from error
    candidates = body.get("candidates") or []
    if not candidates:
        raise LLMUnavailableError("Gemini returned no candidates.")
    try:
        parts = candidates[0]["content"]["parts"]
        content = "".join(p.get("text", "") for p in parts).strip()
    except (KeyError, IndexError, TypeError) as error:
        raise LLMUnavailableError("Gemini returned an unexpected response shape.") from error
    if not content:
        raise LLMUnavailableError("Gemini returned an empty response.")
    return content


def ask_gemini_safe(system_prompt: str, user_prompt: str) -> tuple[bool, str]:
    """Google AI generation as a graceful (ok, text) tuple — never raises."""
    try:
        return True, generate_with_gemini(prompt=user_prompt, system_prompt=system_prompt)
    except LLMUnavailableError as error:
        return False, str(error)
    except Exception as error:  # noqa: BLE001 - best-effort Gemini call, failure surfaced to caller as (False, reason)
        log.debug("[llm] ask_gemini_safe failed: %s", error)
        return False, f"{type(error).__name__}"
