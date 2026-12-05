"""Human Systems — Proactive delivery layer (WP7).

Thin adapter that renders a PushMessage and delivers it to the Captain over
Telegram (Bot API `sendMessage`, urllib, no new dependency).

2026-09-08: Slack retired as a transport (Captain direction — Slack was
disabled). This module previously fanned a push out to both Slack
(`chat_postMessage` DM) and Telegram when both were configured; Telegram is
now the only surface.

Delivery is privacy-first (configured private chat) and degrades
gracefully, so the same code path powers dry-runs, tests, and the on-demand
`/hs push` preview.

Recipient is configured via env: TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID (or
HUMAN_SYSTEMS_TELEGRAM_CHAT).
"""

from __future__ import annotations

import json
import logging
import os
import re
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

_TELEGRAM_MAX = 4096   # Telegram hard limit per message.


def telegram_config() -> tuple[str | None, str | None]:
    """(bot token, chat id) for Telegram delivery, or (None, …) when unconfigured."""
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat = os.environ.get("TELEGRAM_CHAT_ID") or os.environ.get("HUMAN_SYSTEMS_TELEGRAM_CHAT")
    return token, chat


_ITALIC = re.compile(r"(?<![\w])_(?=\S)([^_\n]+?)(?<=\S)_(?![\w])")


def _to_telegram(text: str) -> str:
    """Strip legacy mrkdwn-style markers (`*` bold, `_italic_`, backticks)
    inherited from message templates that predate Slack's retirement — they are
    sent without parse_mode, so they would otherwise show as literal characters.
    Keeps structure, bullets, and emoji. Identifiers such as `a_b_c` are left
    alone. Truncates to Telegram's per-message limit as a last-resort backstop;
    `_split_for_telegram` chunks long messages first."""
    cleaned = _to_telegram_clean(text)
    if len(cleaned) > _TELEGRAM_MAX:
        cleaned = cleaned[: _TELEGRAM_MAX - 1].rstrip() + "…"
    return cleaned


def _split_for_telegram(text: str) -> list[str]:
    """Split a long message into <= _TELEGRAM_MAX chunks on blank-line, then
    line, then hard boundaries — so nothing (e.g. a trailing feedback prompt)
    is silently truncated."""
    cleaned = _to_telegram_clean(text)
    if len(cleaned) <= _TELEGRAM_MAX:
        return [text]
    chunks: list[str] = []
    current = ""
    for para in cleaned.split("\n\n"):
        piece = para if not current else current + "\n\n" + para
        if len(piece) <= _TELEGRAM_MAX:
            current = piece
            continue
        if current:
            chunks.append(current)
            current = ""
        while len(para) > _TELEGRAM_MAX:
            cut = para.rfind("\n", 0, _TELEGRAM_MAX)
            cut = cut if cut > 0 else _TELEGRAM_MAX
            chunks.append(para[:cut].rstrip())
            para = para[cut:].lstrip("\n")
        current = para
    if current:
        chunks.append(current)
    return chunks


def _to_telegram_clean(text: str) -> str:
    return _ITALIC.sub(r"\1", (text or "").replace("*", "").replace("`", ""))


def _send_telegram(text: str, token: str, chat_id: str) -> tuple[bool, str | None]:
    """POST to Telegram sendMessage. Returns (ok, error). Never raises."""
    try:
        _repo = str(Path(__file__).resolve().parents[3])
        if _repo not in sys.path:
            sys.path.insert(0, _repo)
        from core.platform import quiet_delivery
    except Exception as exc:  # noqa: BLE001 - fail closed: without the quiet-delivery guard nothing is sent
        return False, f"quiet delivery guard unavailable, not sending: {type(exc).__name__}"
    if quiet_delivery.is_quiet():
        quiet_delivery.record_suppressed("telegram", len(text), "human_systems")
        return False, quiet_delivery.SUPPRESSED_ERROR
    payload = json.dumps({
        "chat_id": chat_id,
        "text": _to_telegram(text),
        "disable_web_page_preview": True,
    }).encode("utf-8")
    request = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data=payload, method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:  # nosec B310 - url is the fixed api.telegram.org sendMessage endpoint with only the bot token (env var) interpolated, not user input - reviewed 2026-09-12
            body = json.loads(response.read().decode("utf-8"))
        if body.get("ok"):
            return True, None
        return False, str(body.get("description") or "telegram_error")
    except urllib.error.HTTPError as exc:  # pragma: no cover - network dependent
        return False, f"HTTPError({exc.code})"
    except Exception as exc:  # noqa: BLE001 - documented "never raises" network contract, error type returned to caller - pragma: no cover - network dependent
        return False, type(exc).__name__


@dataclass
class DeliveryResult:
    delivered: bool
    channel: str | None
    text: str
    kind: str
    severity: str
    dry_run: bool = False
    error: str | None = None

    def as_dict(self) -> dict:
        return {
            "delivered": self.delivered,
            "channel": self.channel,
            "kind": self.kind,
            "severity": self.severity,
            "dry_run": self.dry_run,
            "error": self.error,
            "text": self.text,
        }


def deliver(message, *, dry_run: bool = False) -> DeliveryResult:
    """Render and deliver a PushMessage to the Captain over Telegram.

    - dry_run, or Telegram unconfigured → returns rendered text, not sent.
    - Otherwise posts to Telegram and reports the outcome.
    Never raises: delivery failure is captured in the result.
    """
    text = message.render()
    tg_token, tg_chat = telegram_config()
    telegram_on = bool(tg_token and tg_chat)

    if dry_run or not telegram_on:
        reason = "dry_run" if dry_run else "no_telegram_config"
        return DeliveryResult(
            delivered=False, channel=f"telegram:{tg_chat}" if telegram_on else None, text=text,
            kind=message.kind, severity=message.severity,
            dry_run=True, error=None if dry_run else reason,
        )

    tg_ok, tg_err = True, None
    for chunk in _split_for_telegram(text):
        tg_ok, tg_err = _send_telegram(chunk, tg_token, tg_chat)
        if not tg_ok:
            break
    log.info("[human-systems.delivery] kind=%s delivered=%s", message.kind, tg_ok)
    return DeliveryResult(
        delivered=tg_ok, channel="telegram" if tg_ok else None, text=text,
        kind=message.kind, severity=message.severity,
        error=None if tg_ok else tg_err,
    )
