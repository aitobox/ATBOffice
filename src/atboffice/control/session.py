# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""One open document, and the registry of every open document.

A :class:`DocumentSession` is what both a window and an agent hold on to. It
owns the document model, the revision counter that optimistic concurrency
checks against, the undo history, and the observers to notify when something
changes. A session has either no window (headless) or exactly one, which is
what makes live co-editing possible: the window and the agent act on the *same*
session instead of two copies of the file.

:class:`SessionManager` answers "is this file already open?" for the GUI and for
MCP alike, replacing the window-list scan that used to live only in
``WindowManager.find_window_for_path``.

Nothing here imports ``PySide6.QtWidgets``: a session works with no GUI.
"""

from __future__ import annotations

import logging
import os
import threading
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from atboffice.core.undo import UndoService

logger = logging.getLogger(__name__)

#: Who asked for a change. Undo steps and change events carry it so the UI can
#: show that an agent, rather than the person, made an edit.
ORIGIN_UI = "ui"
ORIGIN_AGENT = "agent"
ORIGIN_SCRIPT = "script"

#: Notified after a committed change.
Observer = Callable[["ChangeEvent"], None]
#: Run before a command executes, to flush transient editor state into the model.
BeforeCommandHook = Callable[["DocumentSession"], None]


@dataclass(frozen=True)
class ChangeEvent:
    """Something committed to a document.

    Attributes:
        scope: What changed, as a dotted name the views can filter on, e.g.
            ``"cells"``, ``"slides"``, ``"text"`` or ``"document"``.
        detail: Scope-specific facts, e.g. the sheet and range that changed, so
            a view can repaint only that much.
        origin: ``"ui"``, ``"agent"`` or ``"script"``.
        revision: The session revision *after* the change.
        session_id: The session the change belongs to.
    """

    scope: str
    detail: dict[str, Any] = field(default_factory=dict)
    origin: str = ORIGIN_UI
    revision: int = 0
    session_id: str = ""


class StaleRevisionError(RuntimeError):
    """A caller's ``expected_revision`` no longer matches the session."""

    def __init__(self, expected: int, current: int) -> None:
        super().__init__(f"Expected revision {expected}, session is at {current}")
        self.expected = expected
        self.current = current


def session_path_key(path: str | Path) -> str:
    """Normalise a path so the same file compares equal however it was spelled.

    Matches ``WindowManager._path_key`` so the window list and the session list
    cannot disagree about whether a file is already open.
    """
    try:
        resolved = Path(path).resolve()
    except OSError:
        resolved = Path(path).absolute()
    return os.path.normcase(str(resolved))


class DocumentSession:
    """One open document: its model, revision, history, and who is watching it.

    A session is created headless and may later have a window attached (that is
    what ``show_document`` does), or be created by a window opening a file.
    """

    def __init__(
        self,
        *,
        kind: str,
        model: Any = None,
        path: Path | None = None,
        session_id: str | None = None,
        history: UndoService | None = None,
        selection: Any = None,
    ) -> None:
        self.session_id: str = session_id or uuid.uuid4().hex
        self.kind: str = kind
        self.model: Any = model
        self.path: Path | None = path
        self.selection: Any = selection
        self.dirty: bool = False
        #: The caller will not save this document.
        self.read_only: bool = False
        #: Password of the encrypted package this document came from, so a save
        #: can re-protect it. Held in memory only, never written anywhere.
        self.package_password: str | None = None
        #: The document was given a path but has never been written there, so a
        #: file found at that path belongs to somebody else.
        self.never_saved: bool = False
        #: What the reader could not take over faithfully, as translatable
        #: source strings with ``{0}`` for the file name.
        self.load_warnings: list[str] = []
        self._revision: int = 0
        self._history: UndoService | None = history
        self._window: Any | None = None
        self._observers: list[Observer] = []
        self._before_command: list[BeforeCommandHook] = []
        self._closed = False
        # One writer at a time, so a UI edit and an agent edit never interleave.
        self.lock: threading.RLock = threading.RLock()

    def __repr__(self) -> str:
        where = self.path.name if self.path is not None else "<unsaved>"
        return (
            f"<DocumentSession {self.session_id[:8]} {self.kind} {where} "
            f"rev={self._revision} window={'yes' if self._window is not None else 'no'}>"
        )

    # -- identity -------------------------------------------------------------

    @property
    def revision(self) -> int:
        """Increments once per committed change; the optimistic-concurrency token."""
        return self._revision

    @property
    def closed(self) -> bool:
        """True once :meth:`close` has run."""
        return self._closed

    @property
    def path_key(self) -> str | None:
        """The normalised path, or None for a document never saved."""
        return None if self.path is None else session_path_key(self.path)

    def set_path(self, path: Path | None) -> None:
        """Point the session at a different file (Save As, or a first save)."""
        self.path = path

    # -- history --------------------------------------------------------------

    @property
    def history(self) -> UndoService:
        """The document's undo history.

        The session owns it: one bounded history per document, shared by the
        attached window and by any agent editing the same session, so a person's
        Ctrl+Z reverts an agent's edit and the window's Undo list shows it.
        Created on first use, because a session over a model built in memory
        needs no history until something edits it.
        """
        if self._history is None:
            from atboffice.core.undo import UndoService as _UndoService

            self._history = _UndoService()
        return self._history

    @history.setter
    def history(self, service: UndoService | None) -> None:
        self._history = service

    @property
    def has_history(self) -> bool:
        """Whether a history has been created yet, without creating one."""
        return self._history is not None

    # -- window attachment -----------------------------------------------------

    @property
    def window(self) -> Any | None:
        """The attached GUI window, or None while the session is headless."""
        return self._window

    @property
    def has_window(self) -> bool:
        """Whether a window is showing this session."""
        return self._window is not None

    def attach_window(self, window: Any) -> None:
        """Show this session in ``window``.

        Raises:
            RuntimeError: A different window is already attached. A session has
                at most one window, which is what keeps the single-writer
                guarantee meaningful.
        """
        if self._window is window:
            return
        if self._window is not None:
            raise RuntimeError(
                f"Session {self.session_id} already has a window attached; "
                "detach it before attaching another"
            )
        self._window = window

    def detach_window(self, window: Any | None = None) -> None:
        """Stop showing this session in its window; a headless session remains."""
        if window is not None and self._window is not window:
            return
        self._window = None

    # -- observers --------------------------------------------------------------

    def add_observer(self, observer: Observer) -> Callable[[], None]:
        """Watch committed changes; returns a callable that stops watching."""
        self._observers.append(observer)

        def remove() -> None:
            self.remove_observer(observer)

        return remove

    def remove_observer(self, observer: Observer) -> None:
        """Stop notifying ``observer``; unknown observers are ignored."""
        try:
            self._observers.remove(observer)
        except ValueError:
            pass  # Already removed, or never added.

    @property
    def observers(self) -> list[Observer]:
        """The observers currently watching this session."""
        return list(self._observers)

    def add_before_command_hook(self, hook: BeforeCommandHook) -> Callable[[], None]:
        """Run ``hook`` before each command; returns a callable that removes it.

        A window registers one to flush an in-place editor — a half-typed Ledger
        cell, a Lectern text box — into the model, so an agent command never
        runs against a model the person has unsaved keystrokes ahead of.
        """
        self._before_command.append(hook)

        def remove() -> None:
            try:
                self._before_command.remove(hook)
            except ValueError:
                pass  # Already removed.

        return remove

    @property
    def before_command_hooks(self) -> list[BeforeCommandHook]:
        """The flush hooks registered on this session."""
        return list(self._before_command)

    def edit_refusal(self) -> str | None:
        """Why the whole document may not be edited, in words, or None when it may."""
        return None

    def flush_before_command(self) -> None:
        """Run every flush hook. A hook that raises is logged, not propagated."""
        for hook in list(self._before_command):
            try:
                hook(self)
            except Exception:
                logger.exception("before_command hook failed on session %s", self.session_id)

    # -- committing changes --------------------------------------------------

    def check_revision(self, expected: int | None) -> None:
        """Verify ``expected`` still matches, for optimistic concurrency.

        Raises:
            StaleRevisionError: Someone else changed the document first.
        """
        if expected is not None and expected != self._revision:
            raise StaleRevisionError(expected, self._revision)

    def commit(
        self,
        scope: str,
        *,
        detail: dict[str, Any] | None = None,
        origin: str = ORIGIN_UI,
        dirty: bool = True,
    ) -> ChangeEvent:
        """Record that the document changed, and tell everyone watching.

        Returns the :class:`ChangeEvent` that was emitted, so a caller can
        report the new revision back.
        """
        self._revision += 1
        if dirty:
            self.dirty = True
        event = ChangeEvent(
            scope=scope,
            detail=dict(detail or {}),
            origin=origin,
            revision=self._revision,
            session_id=self.session_id,
        )
        self.notify(event)
        return event

    def notify(self, event: ChangeEvent) -> None:
        """Deliver ``event`` to every observer; one that raises is logged."""
        for observer in list(self._observers):
            try:
                observer(event)
            except Exception:
                logger.exception(
                    "Change observer failed for session %s (scope %s)", self.session_id, event.scope
                )

    def mark_saved(self, *, origin: str = ORIGIN_UI) -> None:
        """The document on disk now matches the model.

        Observers are told, so an attached window can follow a Save As an agent
        made and drop its modified mark. The revision does not move: saving is
        not a change to the document.
        """
        self.dirty = False
        self.never_saved = False
        history = self._history
        if history is not None:
            history.set_clean()
        self.notify(
            ChangeEvent(
                scope="saved",
                detail={"path": str(self.path) if self.path else ""},
                origin=origin,
                revision=self._revision,
                session_id=self.session_id,
            )
        )

    # -- lifecycle ------------------------------------------------------------

    def close(self) -> None:
        """Release the session: drop the window, observers and hooks."""
        if self._closed:
            return
        self._closed = True
        self._window = None
        self._observers.clear()
        self._before_command.clear()


#: Session classes the editors provide, as ``kind -> "module:Class"``. Imported
#: on first use, so creating a session for one editor never loads another.
SESSION_CLASSES: dict[str, str] = {
    "spreadsheet": "atboffice.modules.spreadsheet.commands.session:LedgerSession",
    "writer": "atboffice.modules.writer.commands.session:QuireSession",
    "presentation": "atboffice.modules.presentation.commands.session:LecternSession",
}


def session_class_for(kind: str) -> type[DocumentSession]:
    """The session class for documents of ``kind``; :class:`DocumentSession` by default.

    An editor whose session class cannot be imported falls back to the plain
    session, logged, so a document still opens.
    """
    provider = SESSION_CLASSES.get(kind)
    if not provider:
        return DocumentSession
    from importlib import import_module

    module_name, _, attr = provider.partition(":")
    try:
        cls = getattr(import_module(module_name), attr)
    except Exception:
        logger.exception("Could not load the %s session class %s", kind, provider)
        return DocumentSession
    if not (isinstance(cls, type) and issubclass(cls, DocumentSession)):
        logger.error("%s is not a DocumentSession subclass; using the plain session", provider)
        return DocumentSession
    return cls


class SessionManager:
    """Every open document in this process, headless and windowed alike.

    The GUI and MCP both ask this before opening a file, so "this file is
    already open" has one answer however the request arrived.
    """

    def __init__(self) -> None:
        self._sessions: dict[str, DocumentSession] = {}
        self._lock = threading.RLock()

    def __len__(self) -> int:
        return len(self._sessions)

    def __iter__(self) -> Iterator[DocumentSession]:
        return iter(list(self._sessions.values()))

    @property
    def sessions(self) -> list[DocumentSession]:
        """Open sessions, in the order they were created."""
        return list(self._sessions.values())

    def create(
        self,
        *,
        kind: str,
        model: Any = None,
        path: Path | None = None,
        session_id: str | None = None,
        history: UndoService | None = None,
        selection: Any = None,
    ) -> DocumentSession:
        """Open a new session of the class registered for ``kind``, and register it."""
        session = session_class_for(kind)(
            kind=kind,
            model=model,
            path=path,
            session_id=session_id,
            history=history,
            selection=selection,
        )
        self.add(session)
        return session

    def add(self, session: DocumentSession) -> DocumentSession:
        """Register an existing session.

        Raises:
            ValueError: Another session is already registered under that id.
        """
        with self._lock:
            existing = self._sessions.get(session.session_id)
            if existing is not None and existing is not session:
                raise ValueError(f"Session id {session.session_id!r} is already registered")
            self._sessions[session.session_id] = session
        return session

    def get(self, session_id: str) -> DocumentSession | None:
        """The session with ``session_id``, if it is open."""
        return self._sessions.get(session_id)

    def require(self, session_id: str) -> DocumentSession:
        """The session with ``session_id``.

        Raises:
            KeyError: No such session is open.
        """
        session = self._sessions.get(session_id)
        if session is None:
            raise KeyError(session_id)
        return session

    def find_by_path(self, path: str | Path) -> DocumentSession | None:
        """The open session editing ``path``, if any."""
        if not path:
            return None
        key = session_path_key(path)
        for session in list(self._sessions.values()):
            if session.path_key == key:
                return session
        return None

    def find_by_window(self, window: Any) -> DocumentSession | None:
        """The session ``window`` is showing, if it has one."""
        for session in list(self._sessions.values()):
            if session.window is window:
                return session
        return None

    def close(self, session_id: str) -> bool:
        """Close and forget a session; returns whether one was open."""
        with self._lock:
            session = self._sessions.pop(session_id, None)
        if session is None:
            return False
        session.close()
        return True

    def close_all(self) -> None:
        """Close every session (process shutdown, or a test tearing down)."""
        with self._lock:
            sessions = list(self._sessions.values())
            self._sessions.clear()
        for session in sessions:
            session.close()


_manager: SessionManager | None = None


def get_session_manager() -> SessionManager:
    """The process-wide session registry."""
    global _manager
    if _manager is None:
        _manager = SessionManager()
    return _manager


def reset_session_manager() -> SessionManager:
    """Close every session and start a fresh registry; for tests."""
    global _manager
    if _manager is not None:
        _manager.close_all()
    _manager = SessionManager()
    return _manager
