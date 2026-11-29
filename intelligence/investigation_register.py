"""Append-only investigation state, separate from the judgement register.

A mark beside the register records how many lines it held after the last write. Records that are missing, or acknowledged and no longer
readable, stop every read and write until the register and its mark are restored: state is never reverted, reused or guessed. A line
beyond the mark that cannot be read is an interrupted write; it stays on disk and is ignored."""

import fcntl
import json
import logging
import os
from dataclasses import asdict, dataclass, replace
from datetime import date, datetime, timezone
from pathlib import Path
from typing import BinaryIO

HORIZONS = frozenset({"immediate", "emerging", "long-term"})
ROLES = frozenset({"supports", "contradicts", "context"})
log = logging.getLogger(__name__)
STATES = frozenset({"open", "watching", "dormant", "closed", "reopened"})
CLOSE_REASONS = frozenset({"answered", "overtaken", "no longer relevant", "principal direction"})


class RegisterDamaged(RuntimeError):
    """Records are missing or unreadable. Nothing is read from or added to the register until it is restored."""


@dataclass(frozen=True)
class Version:
    id: str
    horizon: str
    event_ids: tuple[str, ...]
    state: str
    actor: str
    reason: str
    at: str
    kind: str = "transition"                          # transition | evidence | review
    added: tuple[tuple[str, str], ...] = ()          # (event id, role) added by this version
    outcome: str = ""
    next_review: str = ""

    def unresolved_events(self, available_event_ids: set[str]) -> tuple[str, ...]:
        return tuple(event_id for event_id in self.event_ids if event_id not in available_event_ids)


class InvestigationRegister:
    def __init__(self, directory: Path):
        self.path = directory / "investigations.jsonl"
        self.mark = directory / "investigations.mark"

    def _read_mark(self) -> tuple[int, frozenset[int]] | None:
        """(acknowledged lines, interrupted line numbers), or None when no mark was ever written."""
        try:
            raw = self.mark.read_bytes()
        except FileNotFoundError:
            return None
        try:
            row = json.loads(raw.decode("utf-8"))
            lines, interrupted = row["lines"], frozenset(row["interrupted"])
        except (ValueError, KeyError, TypeError):
            raise RegisterDamaged("investigation register mark unreadable: restore the register and its mark together") from None
        if type(lines) is not int or lines < 0:
            raise RegisterDamaged("investigation register mark invalid: restore the register and its mark together")
        return lines, interrupted

    def _write_mark(self, lines: int, interrupted: frozenset[int]) -> None:
        temporary = self.mark.with_suffix(".mark.tmp")
        fd = os.open(temporary, os.O_CREAT | os.O_TRUNC | os.O_WRONLY, 0o600)
        try:
            owner = self.path.stat()
            if owner.st_uid != os.geteuid():                  # another user (an operator) must not leave a mark the service cannot read
                os.fchown(fd, owner.st_uid, owner.st_gid)
            os.write(fd, json.dumps({"lines": lines, "interrupted": sorted(interrupted)}).encode("ascii"))
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(temporary, self.mark)
        self._sync_directory()

    def _sync_directory(self) -> None:
        directory = os.open(self.mark.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)

    def _load(self, stream: BinaryIO) -> tuple[list[Version], int, frozenset[int]]:
        """(every readable version, physical lines, interrupted line numbers); raises when acknowledged records are lost. The caller
        holds the exclusive lock: a record the mark has not caught up with is marked here, before anything is returned or refused."""
        lines = stream.readlines()
        mark = self._read_mark()
        if mark is None and lines:
            raise RegisterDamaged("investigation register has records but no mark: restore the register and its mark together")
        marked, interrupted = mark or (0, frozenset())
        if len(lines) < marked:
            raise RegisterDamaged("investigation register has fewer records than last written: restore it")
        versions, dead = [], set(interrupted)
        for n, line in enumerate(lines, 1):
            if n in interrupted:
                continue
            try:
                row = json.loads(line.decode("utf-8"))
                row["event_ids"] = tuple(row["event_ids"])
                row["added"] = tuple(tuple(pair) for pair in row.get("added", ()))
                versions.append(Version(**row))
            except (ValueError, KeyError, TypeError):          # includes bytes that are not text
                if n <= marked:
                    raise RegisterDamaged(f"investigation register line {n} is damaged: restore the register") from None
                log.error("investigation register line %d is an interrupted write; kept on disk, ignored", n)
                dead.add(n)
        if len(lines) > marked:
            os.fsync(stream.fileno())                         # the record is durable before the mark says it exists
            self._write_mark(len(lines), frozenset(dead))
        elif mark is not None:
            self._sync_directory()                            # a mark whose rename was never synced is synced now
        return versions, len(lines), frozenset(dead)

    def history(self, investigation_id: str) -> list[Version]:
        return [v for v in self.versions() if v.id == investigation_id]

    def versions(self) -> list[Version]:
        """Every version of every investigation, in the order written."""
        try:
            stream = self.path.open("rb")
        except FileNotFoundError:
            mark = self._read_mark()
            if not (mark and mark[0]):
                if not self.path.exists():
                    return []
            elif not self.path.exists():
                raise RegisterDamaged("investigation register is missing: restore it") from None
            stream = self.path.open("rb")                     # created by a first write while we looked
        with stream:
            fcntl.flock(stream, fcntl.LOCK_EX)
            return self._load(stream)[0]

    def _locked_history(self, stream: BinaryIO, investigation_id: str) -> tuple[list[Version], int, frozenset[int]]:
        versions, count, dead = self._load(stream)
        return [v for v in versions if v.id == investigation_id], count, dead

    def _append(self, stream: BinaryIO, version: Version, count: int, dead: frozenset[int]) -> Version:
        if self._read_mark() is None:                       # before the first record, so a crash cannot leave records with no mark
            self._write_mark(0, frozenset())
        stream.write((json.dumps(asdict(version), ensure_ascii=True) + "\n").encode("ascii"))
        stream.flush()
        os.fsync(stream.fileno())
        self._write_mark(count + 1, dead)
        return version

    def _open_locked(self) -> BinaryIO:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(self.path, os.O_CREAT | os.O_APPEND | os.O_RDWR, 0o600)
        stream = os.fdopen(fd, "a+b")
        try:
            fcntl.flock(stream, fcntl.LOCK_EX)
            size = os.fstat(fd).st_size
            if size and os.pread(fd, 1, size - 1) != b"\n":      # an interrupted write must not swallow the next record
                os.write(fd, b"\n")
            stream.seek(0)
        except BaseException:
            stream.close()
            raise
        return stream

    def open(self, investigation_id: str, horizon: str, event_ids: list[str], *, actor: str, reason: str) -> Version:
        if horizon not in HORIZONS or not all(value.strip() for value in (investigation_id, actor, reason, *event_ids)):
            raise ValueError("invalid investigation identity, horizon or audit fields")
        with self._open_locked() as stream:
            history, count, dead = self._locked_history(stream, investigation_id)
            if history:
                raise ValueError("investigation already exists")
            return self._append(stream, Version(
                investigation_id, horizon, tuple(dict.fromkeys(event_ids)), "open", actor, reason,
                datetime.now(timezone.utc).isoformat(),
            ), count, dead)

    def transition(self, investigation_id: str, state: str, *, actor: str, reason: str) -> Version:
        if state not in STATES or state == "open" or not actor.strip() or not reason.strip():
            raise ValueError("invalid investigation transition")
        if state == "closed" and reason not in CLOSE_REASONS:
            raise ValueError("invalid investigation closure reason")
        with self._open_locked() as stream:
            history, count, dead = self._locked_history(stream, investigation_id)
            if not history:
                raise KeyError(investigation_id)
            current = history[-1]
            if current.state == state or (current.state == "closed" and state != "reopened"):
                raise ValueError("invalid transition from current state")
            return self._append(stream, replace(
                current, kind="transition", added=(), outcome="", state=state, actor=actor, reason=reason, at=datetime.now(timezone.utc).isoformat(),
            ), count, dead)

    def add_evidence(self, investigation_id: str, event_ids: list[str], role: str, *, actor: str, reason: str) -> Version:
        """Append evidence with its role, including a new role for evidence already linked. State is unchanged, including on a closed investigation: reopening is a separate, explicit
        transition. Judgements are never touched."""
        if role not in ROLES or not event_ids or not all(value.strip() for value in (actor, reason, *event_ids)):
            raise ValueError("evidence needs event ids, a known role, an actor and a reason")
        with self._open_locked() as stream:
            history, count, dead = self._locked_history(stream, investigation_id)
            if not history:
                raise KeyError(investigation_id)
            current = history[-1]
            roles = {event: held for version in history for event, held in version.added}
            changed = tuple(e for e in dict.fromkeys(event_ids) if roles.get(e) != role)
            if not changed:
                raise ValueError("no new evidence to add")
            return self._append(stream, replace(
                current, event_ids=current.event_ids + tuple(e for e in changed if e not in current.event_ids),
                added=tuple((e, role) for e in changed), kind="evidence", outcome="",
                actor=actor, reason=reason, at=datetime.now(timezone.utc).isoformat()), count, dead)

    def review(self, investigation_id: str, *, actor: str, next_review: date | None = None) -> Version:
        """Record a review that found nothing new, so a due review can be shown done. It adds no evidence and changes no state.
        Without a new date, a date still ahead stays outstanding; one that has arrived is discharged by this review."""
        if not actor.strip():
            raise ValueError("a review needs an actor")
        with self._open_locked() as stream:
            history, count, dead = self._locked_history(stream, investigation_id)
            if not history:
                raise KeyError(investigation_id)
            current = history[-1]
            if current.state == "closed":
                raise ValueError("a closed investigation is reopened before it is reviewed")
            return self._append(stream, replace(
                current, kind="review", added=(), outcome="nothing new", reason="review: nothing new", actor=actor,
                next_review=next_review.isoformat() if next_review else
                current.next_review if current.next_review > datetime.now().astimezone().date().isoformat() else "", at=datetime.now(timezone.utc).isoformat()), count, dead)
