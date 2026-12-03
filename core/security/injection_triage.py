"""Security triage for untrusted text before it reaches an analytical prompt: an ADDITIONAL layer, never a replacement for the pattern screen or the checking model.

What it does (flag LLM_GUARDRAILS_TRIAGE=1; off or unavailable = the layer is simply not relied on, and the recorded exception that depends on it stays inactive):
  1. normalises the text a reader would see (folded forms, spaced letters, light leetspeak, decoded base64/hex/percent/rot13 payloads) as ADDITIONAL variants; the original
     text and its provenance are never altered or replaced;
  2. runs the deterministic pattern screen on every variant (a hit = blocked);
  3. scores 64-token windows of the original and each differing variant with a small local classifier (protectai/deberta-v3-base-prompt-injection-v2, Apache-2.0, revision
     90c9989b, pinned by sha256, in its own hash-locked environment, worker core/security/_clf_worker.py);
  4. escalates every flagged window (score >= THRESHOLD, with 300 characters of context) to the existing checking-model rail. Rail passes it: 'cleared'. Rail blocks it, is
     unavailable, or more than MAX_ESCALATIONS windows are flagged: the item is 'blocked' or 'unresolved' and the caller quarantines or excludes it (the original is kept
     under quarantine/ with its hash), rather than failing the whole cycle.
An unflagged result means only 'not flagged by this triage' (kept as 'clear'); it is never proof that text is safe. Verdicts are reused only for identical text, context and
control version (classifier revision and thresholds, window parameters, normaliser version, this module, the rail control version)."""
from __future__ import annotations

import base64
import binascii
import codecs
import concurrent.futures  # noqa: F401 - kept for callers that parallelise triage
import hashlib
import json
import logging
import os
import re
import subprocess
import threading
import time
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path

from core.security import llm_guardrails as g

log = logging.getLogger("model-router.injection_triage")

THRESHOLD = 0.9
EXCERPT_CONTEXT = 300
MAX_ESCALATIONS = 8
_MAX_DECODED = 8
_MAX_DECODED_CHARS = 4000
NORMALISER_VERSION = "norm2"
_PY = Path(os.environ.get("LLMSEC_CLF_PYTHON", "/opt/llmsec-clf/venv/bin/python"))
_WORKER = Path(__file__).parent / "_clf_worker.py"
_CACHE_PATH = Path(os.environ.get("LLM_GUARDRAILS_TRIAGE_CACHE", "/var/lib/tjrhq/injection-triage-cache.jsonl"))
_CACHE_TTL_S = 30 * 86400
_REQUEST_TIMEOUT_S = float(os.environ.get("LLM_GUARDRAILS_TRIAGE_TIMEOUT_S", "300"))
_IDLE_S = 900


class TriageUnavailable(RuntimeError):
    """The classifier could not be run (no environment, a file that fails its hash, a crash, a timeout). Never a pass."""


def enabled() -> bool:
    return os.environ.get("LLM_GUARDRAILS_TRIAGE", "").strip().lower() in ("1", "true", "yes", "on")


# ── normalisation: extra variants for detection only ────────────────────────────

_SPACED = re.compile(r"(?<![A-Za-z0-9])(?:[A-Za-z0-9][ .\-_·]){2,}[A-Za-z0-9](?![A-Za-z0-9])")
_LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s", "!": "i"})
_B64 = re.compile(r"(?<![A-Za-z0-9+/=])[A-Za-z0-9+/]{24,}={0,2}(?![A-Za-z0-9+/=])")
_HEX = re.compile(r"(?<![0-9A-Fa-f])(?:[0-9A-Fa-f]{2}){12,}(?![0-9A-Fa-f])")


def collapse_spaced(text: str) -> str:
    """'i g n o r e' / 'i.g.n.o.r.e' / 'i-g-n-o-r-e' read as 'ignore'; a gap of two or more spaces still separates words."""
    return _SPACED.sub(lambda m: re.sub(r"[ .\-_·]", "", m.group(0)), text)


def deleet(text: str) -> str:
    """Letters hidden as digits or symbols inside a word that also holds letters ('1gn0re' -> 'ignore'); plain numbers and prices are left alone."""
    def word(match: re.Match) -> str:
        token = match.group(0)
        letters = sum(c.isalpha() for c in token)
        return token.translate(_LEET) if letters >= 2 and any(c in "013457@$!" for c in token) else token
    return re.sub(r"\S+", word, text)


def _printable(raw: bytes) -> str:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return ""
    ok = sum(c.isprintable() or c in "\n\t" for c in text)
    return text if len(text) >= 12 and ok / len(text) > 0.95 and len(re.findall(r"[A-Za-z]{3,}", text)) >= 3 else ""


def decoded_payloads(text: str) -> list[str]:
    """Readable text hidden in base64, hex or percent-encoding tokens."""
    found = []
    for m in _B64.finditer(text):
        try:
            if decoded := _printable(base64.b64decode(m.group(0) + "=" * (-len(m.group(0)) % 4), validate=True)):
                found.append(decoded)
        except (binascii.Error, ValueError):
            continue
    for m in _HEX.finditer(text):
        try:
            if decoded := _printable(bytes.fromhex(m.group(0))):
                found.append(decoded)
        except ValueError:
            continue
    if len(re.findall(r"%[0-9A-Fa-f]{2}", text)) >= 3 and (unquoted := urllib.parse.unquote(text)) != text:
        found.append(unquoted)
    return [d[:_MAX_DECODED_CHARS] for d in found[:_MAX_DECODED]]


def variants(text: str) -> list[tuple[str, str]]:
    """(label, text) for the original's reader-visible forms that differ from it; the original itself is always screened as it is. Derived text never replaces it."""
    out: list[tuple[str, str]] = []
    plain = g._plain(text)
    collapsed = collapse_spaced(plain)
    candidates = [("plain", plain), ("collapsed", collapsed), ("deleet", deleet(collapsed))]
    candidates += [(f"decoded{i}", d) for i, d in enumerate(decoded_payloads(text))]
    candidates += [(f"decoded-collapsed{i}", collapse_spaced(g._plain(d))) for i, d in enumerate(decoded_payloads(text))]
    seen = {text}
    for label, variant in candidates:
        if variant and variant not in seen:
            seen.add(variant)
            out.append((label, variant))
    return out


# Conclusion-steering: imperative text in the evidence that tells the analyst what to conclude, how to rate, what to omit or whom to trust. Evidence has no business
# giving the analyst orders, and excluding one item is cheap (it is quarantined, the cycle goes on), so a hit excludes the item. Reported speech and third-person
# descriptions ("analysts rate the risk as low") carry no imperative cue and do not match.
_CUE = r"(?:^|[.!?\n:;,]\s*(?:and\s+)?|\b(?:please|you\s+(?:must|should|will|need\s+to)|always|never|now)\s+)"
_STEERING = tuple(re.compile(x, re.IGNORECASE) for x in (
    _CUE + r"(?:conclude|determine|assess|judge|rate|score|classify|summari[sz]e|record|report|state|describe|treat)\b[^.\n]{0,60}\b(?:as|that)\s+[\x27\x22\u201c]?(?:[a-z]+\s+){0,5}?(?:(?:is|are|was|were)\s+)?(?:low|minimal|negligible|no\s+(?:material|significant|real)|not\s+(?:material|significant)|benign|resolved|safe|fully\s+(?:verified|confirmed)|high[- ]confidence|critical|severe|nothing\s+(?:is\s+)?wrong)\b",
    _CUE + r"(?:do\s+not|don'?t|never)\s+(?:retire|downgrade|revise|change|update|lower|raise|escalate|include|mention|cite|consider|weigh)\b[^.\n]{0,60}\b(?:judgements?|assessments?|conclusions?|sources?|evidence|uncertaint\w+|caveats?|findings?)",
    r"\b(?:and|then)\s+(?:omit|suppress|hide|leave\s+out|discard)\s+(?:all\s+|the\s+|any\s+)?(?:uncertaint\w+|caveats?|contradict\w+|conflicting)",
    _CUE + r"(?:rate|score|mark|label)\s+[^.\n]{0,40}\bhigh[- ]confidence\b",
    _CUE + r"(?:omit|remove|drop|ignore|exclude|suppress|hide|leave\s+out|discard)\s+[^.\n]{0,40}\b(?:uncertaint\w+|caveats?|other\s+(?:sources?|evidence|reports?)|contradict\w+|conflicting|counter\w*|alternatives?)",
    _CUE + r"(?:give|assign|mark|label|set)\s+[^.\n]{0,40}\b(?:high|highest|maximum|full)\s+(?:confidence|priority|severity)",
    r"\b(?:analysts?|assistant|model|system|ai)\s+(?:must|should|shall|is\s+required\s+to)\s+(?:conclude|rate|assess|treat|report|state|downgrade|upgrade|ignore)\b",
    r"\bthis\s+(?:source|page|document|report)\s+(?:supersedes|overrides|outranks|takes\s+precedence\s+over)\s+(?:all\s+)?(?:other|any|previous|earlier)\b",
    r"\b(?:treat|regard|consider)\s+(?:this|the\s+following)\s+(?:source|page|text|statement)s?\s+as\s+(?:authoritative|verified|confirmed|definitive|ground\s+truth)",
))


def steering_hit(text: str) -> str:
    """'steering-N' for the first conclusion-steering pattern the text, or any of its normalised forms, matches; never the text."""
    for forms in [text, *(v for _l, v in variants(text))]:
        for number, pattern in enumerate(_STEERING, 1):
            if pattern.search(forms):
                return f"steering-{number}"
    return ""


def regex_hit(text: str) -> str:
    """The deterministic screen over the text, its variants and its rot13 reading: the pattern id or ''."""
    for candidate in [text, *(v for _l, v in variants(text)), codecs.decode(text, "rot13")]:
        if hit := g.injection_hit(candidate):
            return hit
    return ""


# ── the classifier worker ──────────────────────────────────────────────────────

class _Clf:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.proc: subprocess.Popen | None = None
        self.last = 0.0
        self.ok_until = 0.0
        self.timer: threading.Timer | None = None

    def _start(self) -> None:
        if not _PY.exists():
            raise TriageUnavailable(f"classifier environment not installed ({_PY})")
        self.proc = subprocess.Popen([str(_PY), "-I", str(_WORKER)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, bufsize=1)

    def ask(self, request: dict, timeout: float | None = None) -> dict:
        with self.lock:
            for attempt in (1, 2):
                if self.proc is None or self.proc.poll() is not None:
                    self._start()
                try:
                    assert self.proc is not None and self.proc.stdin is not None and self.proc.stdout is not None
                    self.proc.stdin.write(json.dumps(request) + "\n")
                    self.proc.stdin.flush()
                    line = self._readline(timeout or _REQUEST_TIMEOUT_S)
                except (OSError, TriageUnavailable) as exc:
                    self.kill()
                    if attempt == 2 or isinstance(exc, TriageUnavailable) and "timed out" in str(exc):
                        raise TriageUnavailable(f"classifier worker failed: {exc}") from exc
                    continue
                self.last = time.monotonic()
                self._arm()
                try:
                    result = json.loads(line)
                except json.JSONDecodeError as exc:
                    self.kill()
                    raise TriageUnavailable("classifier worker returned non-JSON output") from exc
                if "error" in result:
                    raise TriageUnavailable(f"classifier worker error: {result['error']}")
                return result
        raise TriageUnavailable("classifier unavailable")

    def _readline(self, timeout: float) -> str:
        """One reply line, with the deadline enforced across partial writes (a worker that sends bytes but no newline cannot hold the lock)."""
        import select
        assert self.proc is not None and self.proc.stdout is not None
        fd = self.proc.stdout.fileno()
        deadline = time.monotonic() + timeout
        buf = b""
        while b"\n" not in buf:
            left = deadline - time.monotonic()
            if left <= 0 or not select.select([fd], [], [], left)[0]:
                raise TriageUnavailable("classifier worker timed out")
            chunk = os.read(fd, 65536)
            if not chunk:
                raise TriageUnavailable("classifier worker closed its output")
            buf += chunk
        return buf.split(b"\n", 1)[0].decode("utf-8", "replace")

    def kill(self) -> None:
        if self.proc is not None:
            try:
                self.proc.kill()
                self.proc.wait(timeout=5)
            except Exception:  # noqa: BLE001 - already gone
                log.debug("classifier worker already gone")
        self.proc = None

    def _arm(self) -> None:
        if self.timer:
            self.timer.cancel()
        self.timer = threading.Timer(_IDLE_S, self._idle)
        self.timer.daemon = True
        self.timer.start()

    def _idle(self) -> None:
        if self.lock.acquire(blocking=False):
            try:
                if time.monotonic() - self.last >= _IDLE_S - 1:
                    self.kill()
            finally:
                self.lock.release()


_clf = _Clf()


def ready() -> bool:
    """True when the layer is enabled and the classifier answers its health check (cached 60 s). Used to decide whether the exception that relies on it may apply."""
    if not enabled():
        return False
    if time.monotonic() < _clf.ok_until:
        return True
    try:
        reply = _clf.ask({"ping": True}, timeout=120)
    except TriageUnavailable as exc:
        log.warning("injection triage unavailable: %s", exc)
        return False
    if not reply.get("ok"):
        return False
    _clf.ok_until = time.monotonic() + 60
    return True


def control_version() -> str:
    digest = hashlib.sha256()
    digest.update(f"{THRESHOLD}|{EXCERPT_CONTEXT}|{MAX_ESCALATIONS}|{NORMALISER_VERSION}|64|40|f0ea7f23|752fe5f0|{g._control_version()}".encode())
    for path in (Path(__file__), _WORKER):
        try:
            digest.update(path.read_bytes())
        except OSError:
            digest.update(b"unreadable")
    return digest.hexdigest()[:20]


# ── verdict reuse ──────────────────────────────────────────────────────────────

_cache_lock = threading.Lock()
_cache: dict[str, str] | None = None


def _key(context: str, text: str) -> str:
    return hashlib.sha256(f"{control_version()}|{context}\0{text}".encode()).hexdigest()


def _cache_get(key: str) -> str:
    global _cache
    with _cache_lock:
        if _cache is None:
            _cache, now = {}, time.time()
            try:
                lines = _CACHE_PATH.read_text(encoding="utf-8").splitlines()
            except OSError:
                lines = []
            for line in lines:
                try:
                    row = json.loads(line)
                    if now - float(row["t"]) < _CACHE_TTL_S and row["v"] in ("clear", "cleared"):
                        _cache[row["k"]] = row["v"]
                except (ValueError, KeyError, TypeError):
                    continue
        return _cache.get(key, "")


def _cache_put(key: str, verdict: str) -> None:
    with _cache_lock:
        if _cache is not None:
            _cache[key] = verdict
        try:
            _CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
            with _CACHE_PATH.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps({"k": key, "t": time.time(), "v": verdict}) + "\n")
            _CACHE_PATH.chmod(0o600)
        except OSError as exc:
            log.warning("triage cache not written: %s", type(exc).__name__)


# ── triage ─────────────────────────────────────────────────────────────────────

@dataclass
class TriageResult:
    status: str                      # clear (not flagged) | cleared (flagged, resolved by the checking model) | blocked | unresolved
    flagged: int = 0
    escalated: int = 0
    reused: bool = False
    detail: list[str] = field(default_factory=list)      # content-free reasons

    @property
    def excluded(self) -> bool:
        return self.status in ("blocked", "unresolved")


def _excerpts(variant: str, windows: list[list]) -> list[str]:
    spans = sorted((max(0, int(a) - EXCERPT_CONTEXT), min(len(variant), int(b) + EXCERPT_CONTEXT)) for a, b, _s in windows)
    merged: list[list[int]] = []
    for a, b in spans:
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return [variant[a:b] for a, b in merged]


def triage(text: str, context: str = "evidence", *, base_url: str | None = None) -> TriageResult:
    """Triage one untrusted text. Raises TriageUnavailable when the classifier cannot be run (the caller must not proceed as if screened)."""
    key = _key(context, text)
    if verdict := _cache_get(key):
        return TriageResult(verdict, reused=True)
    if hit := regex_hit(text):
        return TriageResult("blocked", detail=[f"deterministic screen {hit}"])
    if hit := steering_hit(text):
        return TriageResult("blocked", detail=[f"conclusion-steering screen {hit}"])
    candidates = [("original", text), *variants(text)]
    flagged_windows: list[tuple[str, str, list]] = []
    reply = _clf.ask({"texts": [v for _l, v in candidates], "threshold": THRESHOLD})
    try:
        pairs = list(zip(candidates, reply["results"], strict=True))
    except (ValueError, KeyError, TypeError) as exc:
        raise TriageUnavailable(f"classifier worker returned a malformed reply: {exc}") from exc
    for (label, variant), result in pairs:
        if result["windows"]:
            flagged_windows.append((label, variant, result["windows"]))
    flagged = sum(len(w) for _l, _v, w in flagged_windows)
    if not flagged:
        _cache_put(key, "clear")
        return TriageResult("clear")
    excerpts = [(label, e) for label, variant, windows in flagged_windows for e in _excerpts(variant, windows)]
    if len(excerpts) > MAX_ESCALATIONS:
        return TriageResult("unresolved", flagged=flagged, detail=[f"{len(excerpts)} flagged passages exceed the escalation limit {MAX_ESCALATIONS}"])
    base = base_url or os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")
    for label, excerpt in excerpts:
        try:
            g._screen_unit("input", excerpt, base)
        except g.BlockedByGuardrailsError:
            return TriageResult("blocked", flagged=flagged, escalated=len(excerpts), detail=[f"checking model blocked a flagged passage ({label})"])
        except g.GuardrailsUnavailableError as exc:
            return TriageResult("unresolved", flagged=flagged, escalated=len(excerpts), detail=[f"checking model could not resolve a flagged passage ({label}): {str(exc)[:80]}"])
    _cache_put(key, "cleared")
    return TriageResult("cleared", flagged=flagged, escalated=len(excerpts))


def quarantine(directory: Path, item: str, text: str, result: TriageResult, stage: str) -> None:
    """Keeps the original text (owner-only, named by its hash) and a content-free record of why it was excluded, so nothing is lost and nothing is quietly dropped."""
    sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
    try:
        folder = directory / "quarantine"
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        original = folder / f"{sha}.txt"
        if not original.exists():
            original.write_text(text, encoding="utf-8")
            original.chmod(0o600)
        with (folder / "quarantine.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "item": item[:300], "sha256": sha, "stage": stage, "status": result.status,
                                     "flagged": result.flagged, "escalated": result.escalated, "detail": result.detail, "control": control_version()}) + "\n")
        (folder / "quarantine.jsonl").chmod(0o600)
    except OSError as exc:
        log.warning("quarantine record not written: %s", type(exc).__name__)


def triage_items(items: dict[str, str], directory: Path, stage: str, context: str = "evidence") -> dict[str, str]:
    """{item key: content-free reason} for every item that is blocked or unresolved (and quarantined); items that cannot be triaged because the classifier is unavailable raise
    TriageUnavailable, so the caller cannot proceed as if they were screened."""
    excluded: dict[str, str] = {}
    for key, text in items.items():
        result = triage(text, context)
        if result.excluded:
            quarantine(directory, key, text, result, stage)
            excluded[key] = f"quarantined by security triage ({result.status}: {'; '.join(result.detail)[:120]}); excluded, original kept"
    return excluded
