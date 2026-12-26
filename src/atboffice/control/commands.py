# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Named, parameterised document commands, and the bus that runs them.

Every edit the suite can make is meant to arrive here, whether a person picked
a menu item or an agent sent an MCP request, so there is one implementation of
each edit rather than a GUI copy and an agent copy.

:class:`CommandBus` is what makes that safe:

* one writer at a time per session, so two edits never interleave;
* execution marshalled onto the Qt GUI thread when a window is attached, since
  ``WorkbookModel`` and the scene graph must not be touched off-thread;
* ``before_command`` hooks first, so a half-typed cell is flushed into the
  model before a command reads it;
* an ``expected_revision`` check, so an agent working from a stale read is told
  what it missed instead of overwriting it;
* one undo step per command, tagged with its origin, so ``Ctrl+Z`` reverts an
  agent's edit like any other.

Errors are typed: a caller gets ``unknown_command``, ``invalid_params``,
``stale_revision``, ``protected`` or ``failed`` rather than a stack trace, and
anything unexpected is logged with ``logger.exception`` first.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from PySide6.QtCore import QCoreApplication, QEvent, QMetaObject, QObject, Qt, QThread, Slot

from atboffice.control.schema import InvalidParamsError, coerce_params, schema_for
from atboffice.control.session import (
    ORIGIN_AGENT,
    ORIGIN_SCRIPT,
    ORIGIN_UI,
    ChangeEvent,
    DocumentSession,
    SessionManager,
    StaleRevisionError,
    get_session_manager,
)
from atboffice.core.i18n import safe_tr

logger = logging.getLogger(__name__)

#: Error codes a caller can branch on. Anything unexpected becomes ``failed``.
ERROR_UNKNOWN_COMMAND = "unknown_command"
ERROR_INVALID_PARAMS = "invalid_params"
ERROR_STALE_REVISION = "stale_revision"
ERROR_PROTECTED = "protected"
ERROR_FAILED = "failed"
ERROR_NO_SESSION = "no_session"

#: Accepted ``origin`` values.
ORIGINS = frozenset({ORIGIN_UI, ORIGIN_AGENT, ORIGIN_SCRIPT})


class CommandError(Exception):
    """A command could not run, or ran and failed, for a reason a caller can act on.

    Attributes:
        code: One of the ``ERROR_*`` codes above.
        detail: Extra facts for the caller, e.g. the parameter errors or the
            current revision.
        current_revision: The session's revision when the error was raised, so
            a stale caller can retry without a separate round trip.
    """

    def __init__(
        self,
        code: str,
        message: str = "",
        *,
        detail: dict[str, Any] | None = None,
        current_revision: int | None = None,
    ) -> None:
        super().__init__(message or code)
        self.code = code
        self.detail = dict(detail or {})
        self.current_revision = current_revision

    @property
    def message(self) -> str:
        """What went wrong, in words, for a dialog or a log line."""
        return str(self)

    def as_dict(self) -> dict[str, Any]:
        """The error as a plain object, for an MCP response."""
        payload: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.detail:
            payload["detail"] = self.detail
        if self.current_revision is not None:
            payload["current_revision"] = self.current_revision
        return payload


class ProtectedError(CommandError):
    """The document, sheet or shape refuses the edit (protection, read-only)."""

    def __init__(self, message: str, *, detail: dict[str, Any] | None = None) -> None:
        super().__init__(ERROR_PROTECTED, message, detail=detail)


@dataclass
class CommandResult:
    """What a command did.

    Attributes:
        ok: Whether the command succeeded.
        revision: The session's revision after it ran.
        data: Whatever the command returns — a read command's rows, an edit
            command's summary of what it changed, or None.
        warnings: Translatable source strings the command wants the caller to
            see without failing it.
        error: Set instead of ``data`` when ``ok`` is False.
    """

    ok: bool = True
    revision: int = 0
    data: Any = None
    warnings: list[str] = field(default_factory=list)
    error: CommandError | None = None

    @classmethod
    def failure(cls, error: CommandError, revision: int) -> CommandResult:
        """A result carrying ``error`` instead of data."""
        return cls(ok=False, revision=revision, error=error)

    def as_dict(self) -> dict[str, Any]:
        """The result as a plain object, for an MCP response."""
        payload: dict[str, Any] = {"ok": self.ok, "revision": self.revision}
        if self.ok:
            payload["data"] = self.data
        elif self.error is not None:
            payload["error"] = self.error.as_dict()
        if self.warnings:
            payload["warnings"] = list(self.warnings)
        return payload


#: A command's body. It receives the session and its parsed parameters, and
#: returns whatever the caller should see.
CommandRun = Callable[[DocumentSession, Any], Any]


@dataclass(frozen=True)
class CommandSpec:
    """One named document command.

    Attributes:
        name: Dotted name, e.g. ``"ledger.cell.set_values"``. The first segment
            is the editor the command belongs to.
        label: Chinese source text, as every visible string in the suite is;
            it becomes the undo step's name through ``safe_tr()``.
        params_model: Dataclass describing the parameters, or None for a
            command that takes none.
        run: The command's body.
        undoable: Whether running it pushes an undo step. A read command sets
            this False and does not bump the revision.
        kind: Document kind the command applies to (``"spreadsheet"``,
            ``"writer"``, ``"presentation"``), or None for any.
        summary: One line of prose for ``describe_command``.
        scope: ``ChangeEvent.scope`` to emit; defaults to the name's second
            segment, so ``ledger.cell.set_values`` reports ``"cell"``.
        read_only: The command only reads. Implies no undo step and no
            revision change, and lets a caller list safe commands.
        when_protected: The command also runs on a document that refuses edits,
            as the one that takes the protection off must.
    """

    name: str
    label: str
    run: CommandRun
    params_model: type | None = None
    undoable: bool = True
    kind: str | None = None
    summary: str = ""
    scope: str = ""
    read_only: bool = False
    when_protected: bool = False

    @property
    def namespace(self) -> str:
        """The editor the command belongs to: ``"ledger"`` for ``ledger.cell.set``."""
        return self.name.split(".", 1)[0]

    @property
    def change_scope(self) -> str:
        """What a successful run reports as the change's scope."""
        if self.scope:
            return self.scope
        parts = self.name.split(".")
        return parts[1] if len(parts) > 1 else parts[0]

    @property
    def records_undo(self) -> bool:
        """Whether a run of this command belongs in the undo history."""
        return self.undoable and not self.read_only

    def params_schema(self) -> dict[str, Any]:
        """JSON Schema for this command's parameters."""
        return schema_for(self.params_model)

    def describe(self) -> dict[str, Any]:
        """Everything an agent needs to call this command."""
        return {
            "name": self.name,
            "label": safe_tr(self.label),
            "summary": safe_tr(self.summary) if self.summary else "",
            "kind": self.kind,
            "read_only": self.read_only,
            "undoable": self.records_undo,
            "params_schema": self.params_schema(),
        }


class CommandRegistry:
    """Every command this process knows, by name."""

    def __init__(self) -> None:
        self._specs: dict[str, CommandSpec] = {}

    def __len__(self) -> int:
        return len(self._specs)

    def __contains__(self, name: object) -> bool:
        return name in self._specs

    def register(self, spec: CommandSpec) -> CommandSpec:
        """Add ``spec``.

        Raises:
            ValueError: A different command is already registered under that
                name. Re-registering the *same* spec is allowed, so a command
                module imported twice does not break startup. Two specs built
                separately are different even when they look alike, because
                their ``run`` callables differ.
        """
        existing = self._specs.get(spec.name)
        if existing is not None and existing is not spec and existing != spec:
            raise ValueError(f"Command {spec.name!r} is already registered")
        self._specs[spec.name] = spec
        return spec

    def register_all(self, specs: list[CommandSpec]) -> None:
        """Add several commands, as an editor's command group does."""
        for spec in specs:
            self.register(spec)

    def unregister(self, name: str) -> bool:
        """Remove a command; returns whether one was registered."""
        return self._specs.pop(name, None) is not None

    def get(self, name: str) -> CommandSpec | None:
        """The command registered as ``name``, if any."""
        return self._specs.get(name)

    def require(self, name: str) -> CommandSpec:
        """The command registered as ``name``.

        Raises:
            CommandError: With code ``unknown_command``.
        """
        spec = self._specs.get(name)
        if spec is None:
            raise CommandError(
                ERROR_UNKNOWN_COMMAND,
                f"No command named {name!r}",
                detail={"name": name},
            )
        return spec

    def names(self, kind: str | None = None, *, namespace: str | None = None) -> list[str]:
        """Command names, sorted; narrowed to a document kind or editor if asked.

        A command declaring no ``kind`` applies to any document, so it is listed
        whatever ``kind`` is asked for.
        """
        found = [
            spec.name
            for spec in self._specs.values()
            if (kind is None or spec.kind is None or spec.kind == kind)
            and (namespace is None or spec.namespace == namespace)
        ]
        return sorted(found)

    def specs(self, kind: str | None = None) -> list[CommandSpec]:
        """The commands :meth:`names` would list, in the same order."""
        return [self._specs[name] for name in self.names(kind)]

    def describe(self, name: str) -> dict[str, Any]:
        """``describe_command`` for one command.

        Raises:
            CommandError: With code ``unknown_command``.
        """
        return self.require(name).describe()


class _GuiThreadRunner(QObject):
    """Runs a callable on the thread this object lives in.

    The bus keeps one, moved to the GUI thread, and calls it with a blocking
    queued connection from an agent's thread. Qt owns the hand-off, so the
    document model is only ever touched from the thread that owns it.
    """

    def __init__(self) -> None:
        super().__init__()
        self._lock = threading.Lock()
        self._call: Callable[[], Any] | None = None
        self._result: Any = None
        self._error: BaseException | None = None

    @Slot()
    def _run_pending(self) -> None:
        call, self._call = self._call, None
        if call is None:
            return
        try:
            self._result = call()
        except BaseException as exc:  # re-raised on the calling thread
            self._error = exc

    def call(self, fn: Callable[[], Any]) -> Any:
        """Run ``fn`` on this object's thread and return its result."""
        with self._lock:
            self._call = fn
            self._result = None
            self._error = None
            invoked = QMetaObject.invokeMethod(
                self, "_run_pending", Qt.ConnectionType.BlockingQueuedConnection
            )
            if not invoked:
                self._call = None
                raise RuntimeError("Could not marshal the command onto the GUI thread")
            error, self._error = self._error, None
            result, self._result = self._result, None
        if error is not None:
            raise error
        return result


class CommandBus:
    """Runs commands against sessions, one writer at a time."""

    def __init__(
        self,
        registry: CommandRegistry | None = None,
        sessions: SessionManager | None = None,
    ) -> None:
        self.registry = registry if registry is not None else get_command_registry()
        self._sessions = sessions
        self._runner: _GuiThreadRunner | None = None
        self._runner_lock = threading.Lock()

    @property
    def sessions(self) -> SessionManager:
        """The session registry this bus executes against."""
        return self._sessions if self._sessions is not None else get_session_manager()

    # -- thread marshalling ----------------------------------------------------

    @staticmethod
    def _gui_thread() -> QThread | None:
        """The thread the Qt application lives on, or None without one."""
        app = QCoreApplication.instance()
        return app.thread() if app is not None else None

    def _needs_marshalling(self, session: DocumentSession) -> bool:
        """Whether this call has to hop onto the GUI thread before touching the model."""
        if not session.has_window:
            return False
        gui = self._gui_thread()
        if gui is None:
            return False
        return QThread.currentThread() is not gui

    def _marshal(self, fn: Callable[[], Any]) -> Any:
        """Run ``fn`` on the GUI thread.

        Called on the GUI thread itself it runs ``fn`` directly: a blocking
        queued call to one's own thread is a deadlock, and Qt only refuses it
        with a warning. ``execute`` already checks, so this is a second guard.
        """
        gui = self._gui_thread()
        if gui is None or QThread.currentThread() is gui:
            return fn()
        with self._runner_lock:
            if self._runner is None:
                runner = _GuiThreadRunner()
                gui = self._gui_thread()
                if gui is not None:
                    runner.moveToThread(gui)
                self._runner = runner
            runner = self._runner
        return runner.call(fn)

    def run_on_gui_thread(self, fn: Callable[[], Any]) -> Any:
        """Run ``fn`` on the thread that owns Qt and return its result."""
        return self._marshal(fn)

    def run_waiting_calls(self) -> None:
        """Run calls other threads are blocked on; for a GUI thread about to wait for one."""
        runner = self._runner
        if runner is not None and QThread.currentThread() is runner.thread():
            QCoreApplication.sendPostedEvents(runner, QEvent.Type.MetaCall.value)

    # -- execution -------------------------------------------------------------

    def execute(
        self,
        session_id: str,
        name: str,
        params: dict[str, Any] | None = None,
        *,
        origin: str = ORIGIN_UI,
        expected_revision: int | None = None,
    ) -> CommandResult:
        """Run command ``name`` against session ``session_id``.

        Never raises for an expected problem: a failure comes back as a
        :class:`CommandResult` whose ``error`` says what went wrong and what the
        session's revision is now.
        """
        session = self.sessions.get(session_id)
        if session is None or session.closed:
            return CommandResult.failure(
                CommandError(
                    ERROR_NO_SESSION,
                    f"No open session {session_id!r}",
                    detail={"session_id": session_id},
                ),
                revision=0,
            )

        if origin not in ORIGINS:
            return CommandResult.failure(
                CommandError(
                    ERROR_INVALID_PARAMS,
                    f"Unknown origin {origin!r}",
                    detail={"origin": origin, "expected": sorted(ORIGINS)},
                    current_revision=session.revision,
                ),
                revision=session.revision,
            )

        try:
            spec = self.registry.require(name)
            parsed = coerce_params(spec.params_model, params)
        except CommandError as err:
            err.current_revision = session.revision
            return CommandResult.failure(err, revision=session.revision)
        except InvalidParamsError as err:
            return CommandResult.failure(
                CommandError(
                    ERROR_INVALID_PARAMS,
                    str(err),
                    detail={"errors": err.errors},
                    current_revision=session.revision,
                ),
                revision=session.revision,
            )

        if spec.kind is not None and session.kind != spec.kind:
            return CommandResult.failure(
                CommandError(
                    ERROR_INVALID_PARAMS,
                    f"Command {name!r} applies to {spec.kind} documents, "
                    f"and this session holds a {session.kind} document",
                    detail={"expected_kind": spec.kind, "session_kind": session.kind},
                    current_revision=session.revision,
                ),
                revision=session.revision,
            )

        def body() -> CommandResult:
            return self._run_locked(
                session, spec, parsed, origin=origin, expected_revision=expected_revision
            )

        try:
            if self._needs_marshalling(session):
                result = self._marshal(body)
                return result if isinstance(result, CommandResult) else CommandResult()
            return body()
        except Exception as exc:
            logger.exception("Could not run command %s on session %s", name, session_id)
            return CommandResult.failure(
                CommandError(
                    ERROR_FAILED,
                    str(exc) or type(exc).__name__,
                    detail={"command": name, "exception": type(exc).__name__},
                    current_revision=session.revision,
                ),
                revision=session.revision,
            )

    def _run_locked(
        self,
        session: DocumentSession,
        spec: CommandSpec,
        params: Any,
        *,
        origin: str,
        expected_revision: int | None,
    ) -> CommandResult:
        """Run one command with the session held, on the thread that owns the model."""
        with session.lock:
            try:
                session.check_revision(expected_revision)
            except StaleRevisionError as err:
                return CommandResult.failure(
                    CommandError(
                        ERROR_STALE_REVISION,
                        str(err),
                        detail={"expected_revision": err.expected},
                        current_revision=err.current,
                    ),
                    revision=err.current,
                )

            # A half-typed cell or text box becomes part of the model before the
            # command reads it, so an agent never overwrites unsaved keystrokes.
            session.flush_before_command()

            refusal = None if spec.read_only or spec.when_protected else session.edit_refusal()
            if refusal is not None:
                refused = ProtectedError(refusal)
                refused.current_revision = session.revision
                return CommandResult.failure(refused, revision=session.revision)

            try:
                data = self._invoke(session, spec, params, origin)
            except ProtectedError as err:
                err.current_revision = session.revision
                return CommandResult.failure(err, revision=session.revision)
            except CommandError as err:
                err.current_revision = session.revision
                return CommandResult.failure(err, revision=session.revision)
            except Exception as exc:
                logger.exception("Command %s failed on session %s", spec.name, session.session_id)
                return CommandResult.failure(
                    CommandError(
                        ERROR_FAILED,
                        str(exc) or type(exc).__name__,
                        detail={"command": spec.name, "exception": type(exc).__name__},
                        current_revision=session.revision,
                    ),
                    revision=session.revision,
                )

            warnings: list[str] = []
            if isinstance(data, CommandResult):
                warnings = list(data.warnings)
                data = data.data

            if spec.read_only:
                return CommandResult(
                    ok=True, revision=session.revision, data=data, warnings=warnings
                )

            event: ChangeEvent = session.commit(
                spec.change_scope,
                detail={"command": spec.name},
                origin=origin,
            )
            return CommandResult(ok=True, revision=event.revision, data=data, warnings=warnings)

    def run_for_session(self, session: DocumentSession, fn: Callable[[], Any]) -> Any:
        """Run ``fn`` where this session's document may be touched.

        A session with a window attached is only safe to read or mutate on the
        Qt GUI thread, so a caller outside the command path — saving, closing —
        goes through this rather than touching the model where it stands.
        """
        if self._needs_marshalling(session):
            return self._marshal(fn)
        return fn()

    @staticmethod
    def _invoke(
        session: DocumentSession,
        spec: CommandSpec,
        params: Any,
        origin: str = ORIGIN_UI,
    ) -> Any:
        """Call the command's body, inside one undo step when it records undo.

        The step is tagged with ``origin``, so the window's history can say that
        an agent made it while still letting the person undo it.
        """
        if not spec.records_undo:
            return spec.run(session, params)
        with session.history.macro(safe_tr(spec.label), origin=origin):
            return spec.run(session, params)

    # -- undo / redo -----------------------------------------------------------

    def undo(self, session_id: str, steps: int = 1, *, origin: str = ORIGIN_AGENT) -> CommandResult:
        """Undo ``steps`` steps of a session's history, whoever made them."""
        return self._history_move(session_id, "undo", steps, origin)

    def redo(self, session_id: str, steps: int = 1, *, origin: str = ORIGIN_AGENT) -> CommandResult:
        """Redo ``steps`` steps of a session's history, whoever made them."""
        return self._history_move(session_id, "redo", steps, origin)

    def _history_move(
        self,
        session_id: str,
        kind: str,
        steps: int,
        origin: str = ORIGIN_AGENT,
    ) -> CommandResult:
        session = self.sessions.get(session_id)
        if session is None or session.closed:
            return CommandResult.failure(
                CommandError(
                    ERROR_NO_SESSION,
                    f"No open session {session_id!r}",
                    detail={"session_id": session_id},
                ),
                revision=0,
            )
        history = session.history

        def body() -> CommandResult:
            with session.lock:
                session.flush_before_command()
                done = history.undo_steps(kind, steps)
                event = session.commit(
                    "history", detail={"action": kind, "steps": done}, origin=origin
                )
                return CommandResult(ok=True, revision=event.revision, data={"steps": done})

        try:
            if self._needs_marshalling(session):
                result = self._marshal(body)
                return result if isinstance(result, CommandResult) else CommandResult()
            return body()
        except Exception as exc:
            logger.exception("Could not %s session %s", kind, session_id)
            return CommandResult.failure(
                CommandError(
                    ERROR_FAILED,
                    str(exc) or type(exc).__name__,
                    current_revision=session.revision,
                ),
                revision=session.revision,
            )


_registry: CommandRegistry | None = None
_bus: CommandBus | None = None


#: ``"module:function"`` providers of each editor's commands. The process-wide
#: registry loads them when it is first created; a provider that fails to load
#: is logged and skipped, so one broken editor does not take the others down.
COMMAND_PROVIDERS: tuple[str, ...] = (
    "atboffice.modules.spreadsheet.commands:ledger_commands",
    "atboffice.modules.writer.commands:quire_commands",
    "atboffice.modules.presentation.commands:lectern_commands",
)


def load_builtin_commands(registry: CommandRegistry) -> int:
    """Register every :data:`COMMAND_PROVIDERS` command in ``registry``; returns how many."""
    import importlib

    count = 0
    for provider in COMMAND_PROVIDERS:
        module_name, _, func_name = provider.partition(":")
        try:
            specs = getattr(importlib.import_module(module_name), func_name)()
            registry.register_all(specs)
        except Exception:
            logger.exception("Could not load commands from %s", provider)
            continue
        count += len(specs)
    return count


def get_command_registry() -> CommandRegistry:
    """The process-wide command registry, with every editor's commands."""
    global _registry
    if _registry is None:
        _registry = CommandRegistry()
        load_builtin_commands(_registry)
    return _registry


def get_command_bus() -> CommandBus:
    """The process-wide command bus."""
    global _bus
    if _bus is None:
        _bus = CommandBus(get_command_registry())
    return _bus


def run_on_gui_thread(fn: Callable[[], Any]) -> Any:
    """Run ``fn`` on the thread that owns Qt, whichever thread asks."""
    return get_command_bus().run_on_gui_thread(fn)


def reset_command_bus() -> CommandBus:
    """Start from an empty registry and a fresh bus; for tests."""
    global _registry, _bus
    _registry = CommandRegistry()
    _bus = CommandBus(_registry)
    return _bus
