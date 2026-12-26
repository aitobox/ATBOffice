# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""What agents did: every tool call, live and on disk.

The person can watch calls as they happen and look back at earlier ones, also
those a headless process made while the desktop application was closed. Both
processes append to one JSONL file, readable by its owner alone.

A record says what was asked and how it ended, never a credential: the value of
any key that names one is replaced before the record exists, so nothing
downstream has to remember to hide it. Large values are reduced to their size.

No ``PySide6`` here. Observers are told on whichever thread ran the call.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
import uuid
from collections import deque
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import asdict, dataclass, fields, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from atboffice.utils.app_state import app_state_dir, ensure_private_dir

logger = logging.getLogger(__name__)

#: How an agent reached the tools.
TRANSPORT_BRIDGE = "stdio-bridge"
TRANSPORT_HTTP = "http"
TRANSPORT_HEADLESS = "headless-stdio"
TRANSPORTS = (TRANSPORT_BRIDGE, TRANSPORT_HTTP, TRANSPORT_HEADLESS)

#: The transport of the call being served; the in-app server sets it per request.
current_transport: ContextVar[str] = ContextVar("atboffice_mcp_transport", default=TRANSPORT_HTTP)

STATUS_RUNNING = "running"
STATUS_OK = "ok"
STATUS_ERROR = "error"

RING_SIZE = 500

#: Names another file to use instead of the one in the state directory.
LOG_FILE_ENV = "ATBOFFICE_MCP_LOG_FILE"
LOG_FILE_NAME = "mcp-history.jsonl"
MAX_LOG_BYTES = 5 * 1024 * 1024
LOG_BACKUPS = 2

REDACTED = "***"
_SECRET_KEY = re.compile(r"password|passcode|token|secret|authorization", re.IGNORECASE)
_BASE64 = re.compile(r"[A-Za-z0-9+/_-]+={0,2}")
MAX_TEXT = 300
MAX_ITEMS = 20
MAX_DEPTH = 6


def summarize(value: Any, *, _depth: int = 0) -> Any:
    """``value`` fit to be kept: no credentials, and nothing large.

    The result is plain JSON data in the shape of the original, so a person
    reading it recognises the call.
    """
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, (bytes, bytearray)):
        return f"<{len(value)} bytes>"
    if isinstance(value, str):
        return _summarize_text(value)
    if _depth >= MAX_DEPTH:
        return "…"
    if isinstance(value, dict):
        kept = {
            str(key): REDACTED
            if _SECRET_KEY.search(str(key))
            else summarize(item, _depth=_depth + 1)
            for key, item in list(value.items())[: MAX_ITEMS * 2]
        }
        if len(value) > MAX_ITEMS * 2:
            kept["…"] = f"{len(value) - MAX_ITEMS * 2} more"
        return kept
    if isinstance(value, (list, tuple, set, frozenset)):
        items = list(value)
        short = [summarize(item, _depth=_depth + 1) for item in items[:MAX_ITEMS]]
        if len(items) > MAX_ITEMS:
            short.append(f"… {len(items) - MAX_ITEMS} more")
        return short
    return _summarize_text(str(value))


def _summarize_text(text: str) -> str:
    if len(text) <= MAX_TEXT:
        return text
    if _BASE64.fullmatch(text):
        return f"<{len(text) * 3 // 4} bytes, base64>"
    return f"{text[:MAX_TEXT]}… <{len(text.encode('utf-8', errors='replace'))} bytes>"


@dataclass(frozen=True)
class McpCallRecord:
    """One tool call. A finished call is a new record with the same ``call_id``."""

    call_id: str
    timestamp: str
    pid: int
    transport: str
    tool_name: str
    command_name: str | None = None
    session_id: str | None = None
    document_name: str | None = None
    params_summary: Any = None
    result_summary: Any = None
    status: str = STATUS_RUNNING
    error_code: str | None = None
    error_message: str | None = None
    duration_ms: float | None = None
    revision_before: int | None = None
    revision_after: int | None = None
    undoable: bool = False

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> McpCallRecord:
        """A record from its JSON form, ignoring fields a newer version added.

        Raises:
            TypeError: A required field is missing.
        """
        known = {field.name for field in fields(cls)}
        return cls(**{key: value for key, value in payload.items() if key in known})


Observer = Callable[[McpCallRecord], None]


def log_file_path() -> Path:
    """Where the history is kept, honouring ``ATBOFFICE_MCP_LOG_FILE``."""
    override = os.environ.get(LOG_FILE_ENV, "").strip()
    return Path(override).expanduser() if override else app_state_dir() / "logs" / LOG_FILE_NAME


class HistoryLog:
    """The JSONL file, shared by every ATBOffice process of this account.

    The file is opened for each record, so another process can rotate it at any
    time, on Windows too. A record is one ``write`` in append mode, which keeps
    lines from different processes whole.
    """

    def __init__(self, *, max_bytes: int = MAX_LOG_BYTES, backups: int = LOG_BACKUPS) -> None:
        self._max_bytes = max_bytes
        self._backups = backups
        self._lock = threading.Lock()
        self._failing = False

    def append(self, record: McpCallRecord) -> None:
        """Add a record. A log that cannot be written never fails the call it is about."""
        line = json.dumps(asdict(record), ensure_ascii=False, default=str).encode("utf-8") + b"\n"
        path = log_file_path()
        try:
            with self._lock:
                ensure_private_dir(path.parent)
                self._rotate_if_full(path, len(line))
                flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_BINARY", 0)
                descriptor = os.open(path, flags, 0o600)
                try:
                    os.write(descriptor, line)
                finally:
                    os.close(descriptor)
            self._failing = False
        except OSError:
            if not self._failing:  # Once, not for every call while the disk is full.
                logger.exception("Could not write the MCP history to %s", path)
            self._failing = True

    def _backup(self, path: Path, number: int) -> Path:
        return path.with_name(f"{path.name}.{number}")

    def _rotate_if_full(self, path: Path, incoming: int) -> None:
        """Move a full log aside; one process at a time, or a backup would be lost."""

        def full() -> bool:
            try:
                return path.stat().st_size + incoming > self._max_bytes
            except FileNotFoundError:
                return False

        if not full():
            return
        guard = path.with_name(f"{path.name}.lock")
        try:
            os.close(os.open(guard, os.O_CREAT | os.O_EXCL, 0o600))
        except FileExistsError:
            try:
                if time.time() - guard.stat().st_mtime > 30:
                    guard.unlink(missing_ok=True)  # Left by a process that was killed.
            except FileNotFoundError:
                logger.debug("Another process has just rotated the MCP history")
            return  # Go on in the full file; a later record rotates it.
        try:
            if full():
                for number in range(self._backups, 0, -1):
                    older = path if number == 1 else self._backup(path, number - 1)
                    if older.exists():
                        os.replace(older, self._backup(path, number))
        finally:
            guard.unlink(missing_ok=True)

    def read(self, limit: int = RING_SIZE) -> list[McpCallRecord]:
        """The latest ``limit`` records, oldest first. Damaged lines are skipped."""
        path = log_file_path()
        records: list[McpCallRecord] = []
        for source in (path, *(self._backup(path, n) for n in range(1, self._backups + 1))):
            if len(records) >= limit:
                break
            try:
                lines = source.read_bytes().splitlines()
            except FileNotFoundError:
                continue
            except OSError:
                logger.warning("Could not read %s", source, exc_info=True)
                continue
            older = [record for line in lines if (record := _parse(line)) is not None]
            records = older + records
        return records[-limit:]


def _parse(line: bytes) -> McpCallRecord | None:
    try:
        payload = json.loads(line)
        return McpCallRecord.from_dict(payload)
    except (ValueError, TypeError, AttributeError):
        logger.debug("Skipping an unreadable line in the MCP history")
        return None


class CallHistory:
    """The calls of this process, newest last, and whoever is watching them."""

    def __init__(self, log: HistoryLog | None = None, *, size: int = RING_SIZE) -> None:
        self.log = log if log is not None else HistoryLog()
        self._ring: deque[McpCallRecord] = deque(maxlen=size)
        self._lock = threading.Lock()
        self._observers: list[Observer] = []

    @property
    def records(self) -> list[McpCallRecord]:
        """A copy of the calls kept in memory, oldest first."""
        with self._lock:
            return list(self._ring)

    def add_observer(self, observer: Observer) -> Callable[[], None]:
        """Hear about every call as it starts and ends; returns a callable that stops it."""
        with self._lock:
            self._observers.append(observer)

        def remove() -> None:
            with self._lock:
                if observer in self._observers:
                    self._observers.remove(observer)

        return remove

    def _notify(self, record: McpCallRecord) -> None:
        with self._lock:
            observers = list(self._observers)
        for observer in observers:
            try:
                observer(record)
            except Exception:
                logger.exception("An MCP call observer failed")

    def call(
        self,
        tool: str,
        arguments: dict[str, Any],
        run: Callable[[], dict[str, Any]],
        *,
        session: Callable[[str], Any] = lambda session_id: None,
        undoable: Callable[[str], bool] = lambda command: False,
    ) -> dict[str, Any]:
        """Run a tool and record it.

        Args:
            tool: The tool's name.
            arguments: What the agent passed.
            run: The tool, returning its usual payload.
            session: Finds an open document session by id.
            undoable: Whether a command leaves an undo step.
        """
        command = arguments.get("name") if tool == "execute_command" else None
        session_id = arguments.get("session_id")
        target = session(session_id) if isinstance(session_id, str) else None
        path = arguments.get("path") if target is None else getattr(target, "path", None)
        record = McpCallRecord(
            call_id=uuid.uuid4().hex,
            timestamp=datetime.now(UTC).isoformat(timespec="milliseconds"),
            pid=os.getpid(),
            transport=current_transport.get(),
            tool_name=tool,
            command_name=command if isinstance(command, str) else None,
            session_id=session_id if isinstance(session_id, str) else None,
            document_name=Path(str(path)).name if path else None,
            params_summary=summarize(arguments),
            revision_before=getattr(target, "revision", None),
        )
        with self._lock:
            self._ring.append(record)
        self._notify(record)

        started = time.perf_counter()
        result = run()
        finished = self._finished(record, result, (time.perf_counter() - started) * 1000.0)
        if finished.status == STATUS_OK and record.command_name is not None:
            finished = replace(finished, undoable=undoable(record.command_name))

        with self._lock:
            for index in range(len(self._ring) - 1, -1, -1):
                if self._ring[index].call_id == record.call_id:
                    self._ring[index] = finished
                    break
        self.log.append(finished)
        self._notify(finished)
        return result

    @staticmethod
    def _finished(
        record: McpCallRecord, result: dict[str, Any], duration_ms: float
    ) -> McpCallRecord:
        """``record`` with the outcome a tool's payload describes."""
        described = result.get("session")
        described = described if isinstance(described, dict) else {}
        error = result.get("error")
        error = error if isinstance(error, dict) else {}
        after = described.get("revision", result.get("revision", record.revision_before))
        return replace(
            record,
            status=STATUS_OK if result.get("ok") else STATUS_ERROR,
            duration_ms=round(duration_ms, 1),
            result_summary=summarize(result),
            error_code=error.get("code"),
            error_message=_summarize_text(str(error["message"])) if "message" in error else None,
            session_id=record.session_id or described.get("session_id"),
            document_name=described.get("name") or record.document_name,
            revision_after=after if isinstance(after, int) else None,
        )


_history: CallHistory | None = None
_history_lock = threading.Lock()


def get_call_history() -> CallHistory:
    """This process's call history."""
    global _history
    with _history_lock:
        if _history is None:
            _history = CallHistory()
        return _history


def reset_call_history() -> None:
    """Forget the calls kept in memory, and who was watching; for tests."""
    global _history
    with _history_lock:
        _history = None
