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
    check_command,
    check_open,
    check_restricted,
    check_session,
    check_write,
)

logger = logging.getLogger(__name__)

#: A document that could not be opened because it is protected.
ERROR_PASSWORD_REQUIRED = "password_required"
#: A path that does not exist, or a format nothing opens.
ERROR_UNSUPPORTED = "unsupported_document"
#: The editors' own names for the kinds of document they create.
KIND_ALIASES = {"quire": "writer", "ledger": "spreadsheet", "lectern": "presentation"}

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

    def _session(self, session_id: str) -> DocumentSession | dict[str, Any]:
        """The open session with ``session_id``, or the error to answer with."""
        session = self.sessions.get(session_id)
        if session is None or session.closed:
            return _error(ERROR_NO_SESSION, f"No open session {session_id!r}")
        refusal = check_session(session, restricted=self.host.restricted)
        return _refused(refusal) if refusal is not None else session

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

    def create_document(
        self,
        kind: str,
        path: str | None = None,
        *,
        show: bool = False,
    ) -> dict[str, Any]:
        """Start an empty document, on screen as well when ``show`` asks for it.

        ``path`` is where ``save_document`` will write it. Nothing is written
        now, and a file already there is never taken over.
        """
        from atboffice.control.runtime import UnsupportedDocumentError, new_blank_session

        refusal = check_restricted(restricted=self.host.restricted)
        if refusal is None and path is not None:
            refusal = check_write(
                resolve_path(path), self.sessions, own=None, overwrite=False, restricted=False
            )
        if refusal is not None:
            return _refused(refusal)
        try:
            session = new_blank_session(
                KIND_ALIASES.get(kind.lower(), kind.lower()),
                resolve_path(path) if path is not None else None,
                sessions=self.sessions,
            )
        except UnsupportedDocumentError as err:
            return _error(ERROR_UNSUPPORTED, str(err), kind=kind)
        except Exception as err:
            logger.exception("Could not create a %s document for an agent", kind)
            return _error(ERROR_FAILED, str(err) or type(err).__name__, kind=kind)
        created = _ok(session=describe_session(session))
        if show:
            shown = self.show_document(session.session_id)
            if shown["ok"]:
                created["session"] = shown["session"]
            else:
                # The document exists all the same; say why nobody can see it.
                created["warnings"] = [shown["error"]["message"]]
        return created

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

        session = self._session(session_id)
        if isinstance(session, dict):
            return session
        target = resolve_path(path) if path is not None else None
        if session.read_only and (target is None or session_path_key(target) == session.path_key):
            return _error(
                ERROR_INVALID_PARAMS,
                "This document was opened read-only; pass `path` to save a copy",
                session_id=session_id,
            )

        written = target if target is not None else session.path
        if written is not None:
            refusal = check_write(
                written,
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

    def export_document(
        self,
        session_id: str,
        target_path: str,
        *,
        format: str | None = None,
        options: dict[str, Any] | None = None,
        overwrite: bool = False,
    ) -> dict[str, Any]:
        """Write a document to another file or format; the open document stays as it is.

        ``format`` defaults to the target's extension: any format the editor
        saves, ``pdf``, or ``png`` (one file per page, numbered when there are
        several). ``options`` for PDF and PNG: ``page``, ``dpi`` and, for a
        workbook, ``sheet`` or ``all_sheets``.
        """
        from atboffice.control.export import ExportOptions, export_session, writable_formats
        from atboffice.control.runtime import HeadlessError
        from atboffice.control.schema import InvalidParamsError, coerce_params

        session = self._session(session_id)
        if isinstance(session, dict):
            return session
        refusal = check_restricted(restricted=self.host.restricted)
        if refusal is not None:
            return _refused(refusal)

        def may_write(file: Path) -> None:
            problem = check_write(
                file, self.sessions, own=None, overwrite=overwrite, restricted=False
            )
            if problem is not None:
                raise CommandError(problem.code, problem.message, detail=problem.detail)

        def export() -> list[Path]:
            session.flush_before_command()
            with session.lock:
                return export_session(
                    session,
                    resolve_path(target_path),
                    format=format,
                    options=coerce_params(ExportOptions, options),
                    may_write=may_write,
                )

        try:
            files = self.bus.run_for_session(session, export)
        except CommandError as err:
            return _error(err.code, str(err), **err.detail)
        except (InvalidParamsError, ValueError) as err:
            return _error(ERROR_INVALID_PARAMS, str(err), session_id=session_id)
        except HeadlessError as err:
            return _error(
                ERROR_UNSUPPORTED,
                str(err),
                session_id=session_id,
                formats=writable_formats(session.kind),
            )
        except OSError as err:
            return _error(ERROR_FAILED, str(err), session_id=session_id)
        except Exception as err:
            logger.exception("Could not export session %s for an agent", session_id)
            return _error(ERROR_FAILED, str(err) or type(err).__name__, session_id=session_id)
        return _ok(files=[str(file) for file in files], session=describe_session(session))

    # -- reading ---------------------------------------------------------------

    def read_document_overview(self, session_id: str) -> dict[str, Any]:
        """What a document holds and what is selected, in one call.

        A Quire document gives its headings, counts and caret; a workbook its
        sheets with their used ranges; a deck its slides with titles and layouts.
        """
        from atboffice.control.overview import document_overview

        session = self._session(session_id)
        if isinstance(session, dict):
            return session

        def read() -> dict[str, Any]:
            session.flush_before_command()
            with session.lock:
                return document_overview(session)

        try:
            overview = self.bus.run_for_session(session, read)
        except Exception as err:
            logger.exception("Could not describe session %s for an agent", session_id)
            return _error(ERROR_FAILED, str(err) or type(err).__name__, session_id=session_id)
        return _ok(session=describe_session(session), overview=overview)

    def get_runtime_status(self) -> dict[str, Any]:
        """Which ATBOffice this is, and what it allows."""
        from atboffice import __version__

        open_sessions = self.sessions.sessions
        return _ok(
            mode=self.host.mode,
            version=__version__,
            server=self.host.status(),
            restrict_to_open_documents=self.host.restricted,
            session_count=len(open_sessions),
            window_count=sum(1 for session in open_sessions if session.has_window),
        )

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
        refused = self._session(session_id)
        if isinstance(refused, dict) and refused["error"]["code"] == ERROR_PERMISSION_DENIED:
            return refused
        refusal = check_command(params or {}, restricted=self.host.restricted)
        if refusal is not None:
            return _refused(refusal)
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
        refused = self._session(session_id)
        if isinstance(refused, dict) and refused["error"]["code"] == ERROR_PERMISSION_DENIED:
            return refused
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
        session = self._session(session_id)
        if isinstance(session, dict):
            return session
        service = session.history
        return _ok(undo=service.steps("undo"), redo=service.steps("redo"))

    # -- windows -------------------------------------------------------------

    def show_document(self, session_id: str) -> dict[str, Any]:
        """Attach a GUI window to an open session, so the person can watch.

        Implemented in :mod:`atboffice.mcp.windows` because it is the one tool
        that needs the shell; it is a no-op error when the suite is headless.
        """
        from atboffice.mcp.windows import attach_window_to_session

        session = self._session(session_id)
        if isinstance(session, dict):
            return session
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
    "create_document",
    "open_document",
    "show_document",
    "save_document",
    "export_document",
    "close_document",
    "read_document_overview",
    "list_commands",
    "describe_command",
    "execute_command",
    "undo",
    "redo",
    "history",
    "get_runtime_status",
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
