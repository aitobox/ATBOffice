# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The tools an agent can call, as plain Python.

Kept apart from the MCP transport for two reasons. The ``mcp`` SDK is an
optional dependency, so the suite's own tests must be able to exercise every
tool without it installed; and the same surface serves the stdio server and the
opt-in in-app one, so there is one implementation of each tool rather than two.

The surface is deliberately *generic*. Exposing one MCP tool per editor command
would put hundreds of schemas into an agent's context; instead an agent calls
``list_commands`` and ``describe_command`` to discover what a document supports,
then ``execute_command`` to run it. The commands themselves are registered by
the editors in the Control layer, so a new command becomes available to agents
without anything here changing.

Every tool returns JSON-able data and never raises for an expected problem:
failures come back as ``{"ok": False, "error": {"code": ..., "message": ...}}``
so an agent can act on the code.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from atboffice.control.commands import (
    ERROR_FAILED,
    ERROR_INVALID_PARAMS,
    ERROR_NO_SESSION,
    ERROR_UNKNOWN_COMMAND,
    CommandBus,
    CommandError,
    get_command_bus,
)
from atboffice.control.session import (
    ORIGIN_AGENT,
    DocumentSession,
    SessionManager,
    session_path_key,
)
from atboffice.core.i18n import safe_tr
from atboffice.mcp.host import ToolHost
from atboffice.mcp.policy import (
    ERROR_FILE_EXISTS,
    ERROR_PERMISSION_DENIED,
    Refusal,
    check_open,
    check_write,
)

logger = logging.getLogger(__name__)

#: A document that could not be opened because it is protected.
ERROR_PASSWORD_REQUIRED = "password_required"
#: A path that does not exist, or a format nothing opens.
ERROR_UNSUPPORTED = "unsupported_document"
#: The suite is running with no GUI, so no window can be shown.
ERROR_NO_GUI = "no_gui"


def _error(code: str, message: str, **detail: Any) -> dict[str, Any]:
    """A failed tool call, in the shape every tool uses."""
    payload: dict[str, Any] = {"ok": False, "error": {"code": code, "message": message}}
    if detail:
        payload["error"]["detail"] = detail
    return payload


def _refused(refusal: Refusal) -> dict[str, Any]:
    """A tool call the policy does not allow."""
    return _error(refusal.code, refusal.message, **refusal.detail)


def _ok(**data: Any) -> dict[str, Any]:
    """A successful tool call."""
    return {"ok": True, **data}


def describe_session(session: DocumentSession) -> dict[str, Any]:
    """What an agent needs to know about one open document."""
    history = session.history
    return {
        "session_id": session.session_id,
        "kind": session.kind,
        "path": str(session.path) if session.path is not None else None,
        "name": session.path.name if session.path is not None else None,
        "revision": session.revision,
        "dirty": session.dirty,
        "read_only": session.read_only,
        "has_window": session.has_window,
        "can_undo": bool(history is not None and history.can_undo()),
        "can_redo": bool(history is not None and history.can_redo()),
    }


class ToolSurface:
    """The generic tools, bound to one session registry and command bus."""

    def __init__(
        self,
        bus: CommandBus | None = None,
        sessions: SessionManager | None = None,
        host: ToolHost | None = None,
    ) -> None:
        self._bus = bus
        self._sessions = sessions
        #: The process these tools work in; headless unless the in-app server says so.
        self.host = host if host is not None else ToolHost()

    def with_host(self, host: ToolHost) -> ToolSurface:
        """The same documents and commands, served from ``host``."""
        return ToolSurface(self._bus, self._sessions, host)

    @property
    def bus(self) -> CommandBus:
        """The command bus tools execute against."""
        return self._bus if self._bus is not None else get_command_bus()

    @property
    def sessions(self) -> SessionManager:
        """The session registry tools read."""
        if self._sessions is not None:
            return self._sessions
        return self.bus.sessions

    # -- sessions -------------------------------------------------------------

    def list_sessions(self) -> dict[str, Any]:
        """Every document open in this process, headless or on screen."""
        return _ok(sessions=[describe_session(s) for s in self.sessions.sessions])

    def open_document(
        self,
        path: str,
        *,
        password: str | None = None,
        read_only: bool = False,
    ) -> dict[str, Any]:
        """Open a document, or return the session already holding it.

        A file already open in a window is *not* opened a second time: the agent
        gets that window's session, which is what makes live co-editing work.
        """
        refusal = check_open(resolve_path(path), self.sessions, restricted=self.host.restricted)
        if refusal is not None:
            return _refused(refusal)
        from atboffice.control.runtime import (
            UnsupportedDocumentError,
            open_headless_session,
        )
        from atboffice.model.crypto import (
            EncryptedPackageError,
            PasswordRequiredError,
        )
        from atboffice.vfs.crypto import InvalidPasswordError

        try:
            session = open_headless_session(
                path, password=password, sessions=self.sessions, read_only=read_only
            )
        except PasswordRequiredError:
            return _error(
                ERROR_PASSWORD_REQUIRED,
                "This document is password-protected; pass `password`",
                path=str(path),
            )
        except InvalidPasswordError:
            return _error(ERROR_PASSWORD_REQUIRED, "The password is not correct", path=str(path))
        except EncryptedPackageError as err:
            return _error(ERROR_UNSUPPORTED, str(err), path=str(path))
        except (FileNotFoundError, UnsupportedDocumentError) as err:
            return _error(ERROR_UNSUPPORTED, str(err), path=str(path))
        except Exception as err:
            logger.exception("Could not open %s for an agent", path)
            return _error(ERROR_FAILED, str(err) or type(err).__name__, path=str(path))
        opened = _ok(session=describe_session(session))
        if session.load_warnings:
            name = session.path.name if session.path is not None else str(path)
            opened["warnings"] = [safe_tr(text, name) for text in session.load_warnings]
        return opened

    def save_document(
        self,
        session_id: str,
        *,
        path: str | None = None,
        overwrite: bool = False,
    ) -> dict[str, Any]:
        """Write a document to disk, optionally somewhere else.

        A file already at ``path`` is only replaced with ``overwrite=True``; the
        document's own file needs no such permission.
        """
        from atboffice.control.runtime import (
            HeadlessError,
            UnsupportedDocumentError,
            save_session,
        )

        session = self.sessions.get(session_id)
        if session is None or session.closed:
            return _error(ERROR_NO_SESSION, f"No open session {session_id!r}")
        target = resolve_path(path) if path is not None else None
        if session.read_only and (target is None or session_path_key(target) == session.path_key):
            return _error(
                ERROR_INVALID_PARAMS,
                "This document was opened read-only; pass `path` to save a copy",
                session_id=session_id,
            )

        if target is not None:
            refusal = check_write(
                target,
                self.sessions,
                own=session,
                overwrite=overwrite,
                restricted=self.host.restricted,
            )
            if refusal is not None:
                return _refused(refusal)

        # A window showing this document may hold unflushed editor state.
        session.flush_before_command()

        def _save() -> Any:
            with session.lock:
                return save_session(session, target)

        try:
            # Reading a windowed document off the GUI thread is not safe.
            written = self.bus.run_for_session(session, _save)
        except (HeadlessError, UnsupportedDocumentError) as err:
            return _error(ERROR_UNSUPPORTED, str(err), session_id=session_id)
        except OSError as err:
            return _error(ERROR_FAILED, str(err), session_id=session_id)
        except Exception as err:
            logger.exception("Could not save session %s for an agent", session_id)
            return _error(ERROR_FAILED, str(err) or type(err).__name__, session_id=session_id)
        return _ok(path=str(written), session=describe_session(session))

    def close_document(self, session_id: str, *, discard: bool = False) -> dict[str, Any]:
        """Close a document.

        An unsaved document is kept unless ``discard`` says to drop the changes,
        so an agent cannot throw away the person's work by accident.
        """
        from atboffice.control.runtime import close_session

        session = self.sessions.get(session_id)
        if session is None or session.closed:
            return _error(ERROR_NO_SESSION, f"No open session {session_id!r}")
        if session.dirty and not discard:
            return _error(
                ERROR_INVALID_PARAMS,
                "This document has unsaved changes; save it, or pass discard=true",
                session_id=session_id,
            )
        if session.has_window:
            return _error(
                ERROR_INVALID_PARAMS,
                "This document is open in a window; close the window instead",
                session_id=session_id,
            )
        closed = close_session(session, sessions=self.sessions)
        return _ok(closed=closed, session_id=session_id)

    # -- commands --------------------------------------------------------------

    def list_commands(
        self,
        kind: str | None = None,
        *,
        session_id: str | None = None,
    ) -> dict[str, Any]:
        """Command names, narrowed to what a document kind supports.

        Passing ``session_id`` narrows to that document's kind, which is the
        usual way an agent avoids reading schemas it cannot use.
        """
        if session_id is not None:
            session = self.sessions.get(session_id)
            if session is None or session.closed:
                return _error(ERROR_NO_SESSION, f"No open session {session_id!r}")
            kind = session.kind
        return _ok(kind=kind, commands=self.bus.registry.names(kind))

    def describe_command(self, name: str) -> dict[str, Any]:
        """A command's label, summary and JSON Schema."""
        try:
            described = self.bus.registry.describe(name)
        except CommandError as err:
            return _error(err.code, str(err), **err.detail)
        return _ok(command=described)

    def execute_command(
        self,
        session_id: str,
        name: str,
        params: dict[str, Any] | None = None,
        *,
        expected_revision: int | None = None,
    ) -> dict[str, Any]:
        """Run a command against a document.

        ``expected_revision`` is the revision the agent last read. When the
        document has moved on the call is refused with ``stale_revision`` and
        the current revision, instead of overwriting what it did not see.
        """
        result = self.bus.execute(
            session_id,
            name,
            params or {},
            origin=ORIGIN_AGENT,
            expected_revision=expected_revision,
        )
        payload = result.as_dict()
        session = self.sessions.get(session_id)
        if session is not None and not session.closed:
            payload["session"] = describe_session(session)
        return payload

    # -- history ----------------------------------------------------------------

    def undo(self, session_id: str, steps: int = 1) -> dict[str, Any]:
        """Undo the last ``steps`` steps, whoever made them."""
        return self._history(session_id, "undo", steps)

    def redo(self, session_id: str, steps: int = 1) -> dict[str, Any]:
        """Redo the last ``steps`` undone steps."""
        return self._history(session_id, "redo", steps)

    def _history(self, session_id: str, kind: str, steps: int) -> dict[str, Any]:
        if not isinstance(steps, int) or isinstance(steps, bool) or steps < 1:
            return _error(ERROR_INVALID_PARAMS, "steps must be a positive whole number")
        mover = self.bus.undo if kind == "undo" else self.bus.redo
        payload = mover(session_id, steps).as_dict()
        session = self.sessions.get(session_id)
        if session is not None and not session.closed:
            payload["session"] = describe_session(session)
        return payload

    def history(self, session_id: str) -> dict[str, Any]:
        """What this document can undo and redo, newest first.

        Each step says who made it — ``"ui"`` for the person, ``"agent"`` for an
        agent, ``"script"`` for a script — so an agent can see what it changed
        and what the person did.
        """
        session = self.sessions.get(session_id)
        if session is None or session.closed:
            return _error(ERROR_NO_SESSION, f"No open session {session_id!r}")
        service = session.history
        return _ok(undo=service.steps("undo"), redo=service.steps("redo"))

    # -- windows -------------------------------------------------------------

    def show_document(self, session_id: str) -> dict[str, Any]:
        """Attach a GUI window to an open session, so the person can watch.

        Implemented in :mod:`atboffice.mcp.windows` because it is the one tool
        that needs the shell; it is a no-op error when the suite is headless.
        """
        from atboffice.mcp.windows import attach_window_to_session

        session = self.sessions.get(session_id)
        if session is None or session.closed:
            return _error(ERROR_NO_SESSION, f"No open session {session_id!r}")
        if session.has_window:
            return _ok(session=describe_session(session), created=False)
        try:
            created = attach_window_to_session(session)
        except RuntimeError as err:
            return _error(ERROR_NO_GUI, str(err), session_id=session_id)
        except Exception as err:
            logger.exception("Could not show session %s", session_id)
            return _error(ERROR_FAILED, str(err) or type(err).__name__, session_id=session_id)
        return _ok(session=describe_session(session), created=created)


#: Names of every generic tool, in the order an agent meets them.
TOOL_NAMES: tuple[str, ...] = (
    "list_sessions",
    "open_document",
    "show_document",
    "save_document",
    "close_document",
    "list_commands",
    "describe_command",
    "execute_command",
    "undo",
    "redo",
    "history",
)


def resolve_path(path: str | Path) -> Path:
    """Expand and absolutise a path an agent sent."""
    return Path(path).expanduser().absolute()


__all__ = [
    "ERROR_FAILED",
    "ERROR_FILE_EXISTS",
    "ERROR_INVALID_PARAMS",
    "ERROR_NO_GUI",
    "ERROR_NO_SESSION",
    "ERROR_PASSWORD_REQUIRED",
    "ERROR_PERMISSION_DENIED",
    "ERROR_UNKNOWN_COMMAND",
    "ERROR_UNSUPPORTED",
    "TOOL_NAMES",
    "ToolSurface",
    "describe_session",
    "resolve_path",
]
