# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Open, edit and save documents with no window and no display.

Writer layout and slide rendering need ``QFontMetrics``, so "headless" does not
mean "no Qt": it means a :class:`~PySide6.QtGui.QGuiApplication` on the
``offscreen`` platform, with none of the things a desktop session starts — no
Start Center, no crash-recovery prompt, no autosave timer. An MCP server, a
script or a test can then open a file, run commands through the
:class:`~atboffice.control.commands.CommandBus`, save, and exit without leaving
a recovery draft behind.

Loading and saving a document is per-editor work, so it goes through a loader
table rather than being written out here. The built-in loaders hand the file to
the editor's own :class:`~atboffice.model.formats.FormatAdapter` list, which is
what its windows use.

``QGuiApplication`` lives in ``QtGui``: this is the one Control module that
needs more than ``QtCore``, and the architecture gate exempts it by name.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PySide6.QtGui import QGuiApplication

from atboffice.control.session import DocumentSession, SessionManager, get_session_manager
from atboffice.model.crypto import ENCRYPTABLE_SUFFIXES, DecryptedSource, open_source
from atboffice.model.formats import (
    PRESENTATION,
    SPREADSHEET,
    WRITER,
    FormatAdapter,
    ReadResult,
    get_format_registry,
)
from atboffice.vfs.opc import is_package_file

logger = logging.getLogger(__name__)

#: Qt platform plugin used when there is no display.
OFFSCREEN_PLATFORM = "offscreen"


class HeadlessError(RuntimeError):
    """A headless document could not be opened or saved."""


class UnsupportedDocumentError(HeadlessError):
    """No loader knows how to open or save this document kind or extension."""


@dataclass(frozen=True)
class DocumentLoader:
    """How to read and write one document kind without a GUI.

    Attributes:
        kind: ``"writer"``, ``"spreadsheet"`` or ``"presentation"``.
        extensions: Extensions this loader handles.
        load: ``load(source, path)``, where ``source`` is a path or
            already-decrypted bytes. Returns the model, or a
            :class:`~atboffice.model.formats.ReadResult` when there are
            warnings to pass on with it.
        save: ``save(model, target, original) -> None``. ``original`` is the
            package the model was read from — a path, or the decrypted bytes of
            a protected file — so a writer that patches package XML in place can
            carry over the parts the suite does not model.
        write_extensions: The extensions ``save`` can write.
        blank: Builds the empty document File > New starts with.
    """

    kind: str
    extensions: tuple[str, ...]
    load: Callable[[Path | bytes, Path | None], Any]
    save: Callable[[Any, Path, Path | bytes | None], None]
    write_extensions: tuple[str, ...] = ()
    blank: Callable[[], Any] | None = None


def _load_document(source: Path | bytes, path: Path | None) -> Any:
    """Read any Quire format through its format adapter, as a window does."""
    from atboffice.model.formats import ReadOptions, UnsupportedFormatError
    from atboffice.modules.writer.io.adapters import read_document

    target = _named_source(source, path)
    payload = source if isinstance(source, bytes) else None
    try:
        return read_document(target, ReadOptions(path=target), source=payload)
    except UnsupportedFormatError as err:
        raise UnsupportedDocumentError(str(err)) from err


def _save_document(model: Any, target: Path, original: Path | bytes | None) -> None:
    """Write a document through the Quire adapter for ``target``'s extension."""
    from atboffice.model.formats import UnsupportedFormatError
    from atboffice.modules.writer.io.adapters import write_document

    try:
        write_document(model, target)
    except UnsupportedFormatError as err:
        raise UnsupportedDocumentError(str(err)) from err


def _named_source(source: Path | bytes, path: Path | None) -> Path:
    """The file a source came from; its name is part of deciding the format."""
    target = path if path is not None else (source if isinstance(source, Path) else None)
    if target is None:
        raise UnsupportedDocumentError("A document read from bytes needs its file name")
    return target


def _load_workbook(source: Path | bytes, path: Path | None) -> Any:
    """Read any Ledger format through its format adapter, as a window does."""
    from atboffice.model.formats import ReadOptions, UnsupportedFormatError
    from atboffice.modules.spreadsheet.io.adapters import read_workbook

    target = _named_source(source, path)
    payload = source if isinstance(source, bytes) else None
    try:
        return read_workbook(target, ReadOptions(path=target), source=payload)
    except UnsupportedFormatError as err:
        raise UnsupportedDocumentError(str(err)) from err


def _save_workbook(model: Any, target: Path, original: Path | bytes | None) -> None:
    """Write a workbook through the adapter for ``target``'s extension.

    The original package is the ``.xlsx`` writer's starting point, so parts the
    model does not own survive the round trip exactly as they do when a window
    saves.
    """
    from atboffice.model.formats import UnsupportedFormatError, WriteOptions
    from atboffice.modules.spreadsheet.io.adapters import writer_for

    adapter = writer_for(target)
    if adapter is None:
        raise UnsupportedDocumentError(f"Ledger cannot save {target.suffix or target.name}")
    options = WriteOptions(extras={"source_opc": original})
    try:
        adapter.write(model, target, options)
    except UnsupportedFormatError as err:
        raise UnsupportedDocumentError(str(err)) from err


def _load_presentation(source: Path | bytes, path: Path | None) -> Any:
    """Read any Lectern format through its format adapter, as a window does."""
    from atboffice.model.formats import ReadOptions, UnsupportedFormatError
    from atboffice.modules.presentation.io.adapters import read_presentation

    target = _named_source(source, path)
    payload = source if isinstance(source, bytes) else None
    try:
        return read_presentation(target, ReadOptions(path=target), source=payload)
    except UnsupportedFormatError as err:
        raise UnsupportedDocumentError(str(err)) from err


def _save_presentation(model: Any, target: Path, original: Path | bytes | None) -> None:
    """Write a deck through the Lectern adapter for ``target``'s extension."""
    from atboffice.model.formats import UnsupportedFormatError
    from atboffice.modules.presentation.io.adapters import write_presentation

    try:
        write_presentation(model, target)
    except UnsupportedFormatError as err:
        raise UnsupportedDocumentError(str(err)) from err


def _adapter_extensions(adapters: list[FormatAdapter]) -> tuple[str, ...]:
    """Every extension ``adapters`` declare, each once, in their order."""
    return tuple(dict.fromkeys(ext for adapter in adapters for ext in adapter.extensions))


def _writable_extensions(adapters: list[FormatAdapter]) -> tuple[str, ...]:
    """The extensions ``adapters`` can save to, which may be fewer than they read."""
    return tuple(
        dict.fromkeys(
            ext
            for adapter in adapters
            if adapter.capabilities.can_write
            for ext in getattr(adapter, "write_extensions", adapter.extensions)
        )
    )


def _blank_document() -> Any:
    from atboffice.modules.writer.io.adapters import empty_document

    return empty_document()


def _blank_workbook() -> Any:
    from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel

    return WorkbookModel()


def _blank_presentation() -> Any:
    from atboffice.modules.presentation.models.presentation import Presentation

    return Presentation.create_new()


def builtin_loaders() -> list[DocumentLoader]:
    """Loaders over each editor's own format adapters.

    A window reads and writes through the same adapters, so a file that opens on
    screen opens headlessly too, and saves to the same formats.
    """
    from atboffice.modules.presentation.io.adapters import presentation_adapters
    from atboffice.modules.spreadsheet.io.adapters import spreadsheet_adapters
    from atboffice.modules.writer.io.adapters import writer_adapters

    return [
        DocumentLoader(
            kind=WRITER,
            extensions=_adapter_extensions(writer_adapters()),
            load=_load_document,
            save=_save_document,
            write_extensions=_writable_extensions(writer_adapters()),
            blank=_blank_document,
        ),
        DocumentLoader(
            kind=SPREADSHEET,
            extensions=_adapter_extensions(spreadsheet_adapters()),
            load=_load_workbook,
            save=_save_workbook,
            write_extensions=_writable_extensions(spreadsheet_adapters()),
            blank=_blank_workbook,
        ),
        DocumentLoader(
            kind=PRESENTATION,
            extensions=_adapter_extensions(presentation_adapters()),
            load=_load_presentation,
            save=_save_presentation,
            write_extensions=_writable_extensions(presentation_adapters()),
            blank=_blank_presentation,
        ),
    ]


_loaders: dict[str, DocumentLoader] = {}


def register_loader(loader: DocumentLoader) -> None:
    """Teach the headless runtime a document kind, replacing any earlier loader."""
    _ensure_loaders()
    _loaders[loader.kind] = loader


def get_loader(kind: str) -> DocumentLoader | None:
    """The loader for ``kind``, if one is registered."""
    _ensure_loaders()
    return _loaders.get(kind)


def reset_loaders() -> None:
    """Put the built-in loaders back; for tests."""
    _loaders.clear()
    _ensure_loaders()


def _ensure_loaders() -> None:
    if not _loaders:
        for loader in builtin_loaders():
            _loaders[loader.kind] = loader


def _require_loader(kind: str | None, path: Path) -> DocumentLoader:
    """The loader for ``path``.

    Raises:
        UnsupportedDocumentError: Nothing opens this kind, or this extension.
    """
    if kind is None:
        raise UnsupportedDocumentError(f"No format adapter opens {path.name}")
    loader = get_loader(kind)
    if loader is None:
        raise UnsupportedDocumentError(f"No headless loader for {kind} documents")
    suffix = path.suffix.lower()
    if suffix not in loader.extensions:
        raise UnsupportedDocumentError(
            f"The headless {kind} loader does not handle {suffix or path.name}; "
            f"it handles {', '.join(loader.extensions)}"
        )
    return loader


# -- the application ----------------------------------------------------------


def ensure_headless_application(argv: list[str] | None = None) -> QGuiApplication:
    """Return a ``QGuiApplication`` suitable for offscreen work, creating one if needed.

    An application the caller already made — a real GUI session, or pytest's —
    is returned untouched, so attaching a window to a headless session later is
    just a matter of creating one. Only when this function has to create the
    application does it force the ``offscreen`` platform.
    """
    from atboffice.core.app import ensure_gui_application

    return ensure_gui_application(argv, platform=OFFSCREEN_PLATFORM)


def ensure_widget_application() -> None:
    """Make sure this process can paint with the editors' own views.

    Those are widgets, which a bare ``QGuiApplication`` cannot hold. A desktop
    session's application is used as it is. Without one an application is made on
    the ``offscreen`` platform: fonts and look are the suite's own, and there is
    no Start Center, no recovery prompt and no autosave.

    Raises:
        HeadlessError: The process already has an application without widgets.
    """
    global _application
    app = QGuiApplication.instance()
    if app is None:
        from atboffice.core.app import create_application

        # Not a default: a desktop session's own platform would put a process
        # nobody is looking at on the person's screen.
        os.environ["QT_QPA_PLATFORM"] = OFFSCREEN_PLATFORM
        _application = create_application([])
    elif not app.inherits("QApplication"):
        raise HeadlessError("This process has no widget application, so nothing can be drawn")


#: Keeps an application made here alive; Qt goes away with the last reference.
_application: Any = None


@contextmanager
def headless_application(argv: list[str] | None = None) -> Iterator[QGuiApplication]:
    """Run a block with an offscreen application available."""
    yield ensure_headless_application(argv)


# -- sessions ------------------------------------------------------------------


def open_headless_session(
    path: str | Path,
    *,
    password: str | None = None,
    sessions: SessionManager | None = None,
    read_only: bool = False,
) -> DocumentSession:
    """Open ``path`` into a session with no window attached.

    Opening a file that is already open returns the session that holds it, so a
    headless caller and a GUI window converge on one document rather than two.

    Args:
        path: Document to open.
        password: Password for an encrypted package. Without one, an encrypted
            file raises ``PasswordRequiredError``: a headless caller has no
            dialog to answer.
        sessions: Registry to open into; the process-wide one by default.
        read_only: Record that the caller will not save.

    Raises:
        FileNotFoundError: ``path`` does not exist.
        UnsupportedDocumentError: No loader opens it.
        HeadlessError: The loader produced no model.
    """
    target = Path(path).expanduser()
    try:
        target = target.resolve()
    except OSError:
        target = target.absolute()
    if not target.is_file():
        raise FileNotFoundError(f"No such document: {target}")

    registry = sessions if sessions is not None else get_session_manager()
    existing = registry.find_by_path(target)
    if existing is not None and not existing.closed:
        return existing

    ensure_headless_application()

    kind = get_format_registry().detect_kind(target)
    loader = _require_loader(kind, target)

    # Encrypted packages are unwrapped by the same Model-layer pre-stage a
    # window uses; with no dialog to answer, the password must be given.
    decrypted: DecryptedSource = open_source(target, None, password=password)

    from atboffice.core.undo import UndoService

    loaded = loader.load(decrypted.source, target)
    model = loaded.model if isinstance(loaded, ReadResult) else loaded
    if model is None:
        raise HeadlessError(f"Could not read {target.name}")

    session = registry.create(
        kind=loader.kind,
        model=model,
        path=target,
        history=UndoService(),
    )
    # A session may open read-only by itself (a workbook's password to modify).
    session.read_only = read_only or session.read_only
    session.package_password = decrypted.password
    if isinstance(loaded, ReadResult):
        session.load_warnings = list(loaded.warnings)
    return session


def new_blank_session(
    kind: str,
    path: Path | None = None,
    *,
    sessions: SessionManager | None = None,
) -> DocumentSession:
    """Open a session over an empty document, as File > New does.

    ``path`` is where a later save goes; nothing is written now.

    Raises:
        UnsupportedDocumentError: No editor makes this kind, or saves to ``path``.
    """
    loader = get_loader(kind)
    if loader is None or loader.blank is None:
        raise UnsupportedDocumentError(f"No editor creates {kind!r} documents")
    if path is not None and path.suffix.lower() not in loader.write_extensions:
        raise UnsupportedDocumentError(
            f"A {kind} document cannot be saved as {path.suffix or path.name}; "
            f"use one of {', '.join(loader.write_extensions)}"
        )
    ensure_headless_application()
    session = new_headless_session(kind, loader.blank(), sessions=sessions)
    session.set_path(path)
    session.never_saved = True
    return session


def new_headless_session(
    kind: str,
    model: Any,
    *,
    sessions: SessionManager | None = None,
) -> DocumentSession:
    """Open a session over a model built in memory, with no file behind it."""
    ensure_headless_application()
    from atboffice.core.undo import UndoService

    registry = sessions if sessions is not None else get_session_manager()
    return registry.create(kind=kind, model=model, path=None, history=UndoService())


def save_session(
    session: DocumentSession,
    target: str | Path | None = None,
    *,
    password: str | None = None,
) -> Path:
    """Write ``session``'s document to disk and mark it saved.

    Args:
        session: Session to save.
        target: Where to write; the session's own path by default.
        password: Re-encrypt the saved package with this password. Defaults to
            the password the file was opened with, so saving a protected
            document keeps it protected.

    Returns:
        The path written.

    Raises:
        HeadlessError: The session has no path and none was given.
        UnsupportedDocumentError: No loader writes this document.
    """
    destination = Path(target).expanduser() if target is not None else session.path
    if destination is None:
        raise HeadlessError("This document has never been saved; pass a target path")
    destination = destination.absolute()

    write_copy(session, destination, password=password)
    session.set_path(destination)
    session.mark_saved()
    return destination


def write_copy(session: DocumentSession, destination: Path, *, password: str | None = None) -> Path:
    """Write ``session``'s document to ``destination``, leaving the session as it is.

    Raises:
        UnsupportedDocumentError: No loader writes this document there.
    """
    loader = _require_loader(session.kind, destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    passcode = password if password is not None else session.package_password
    with scratch_file(destination) as scratch:
        loader.save(session.model, scratch, _original_source(session, passcode))
        if passcode and destination.suffix.lower() in ENCRYPTABLE_SUFFIXES:
            _encrypt_in_place(scratch, passcode)
    return destination


@contextmanager
def scratch_file(destination: Path) -> Iterator[Path]:
    """A file to write instead of ``destination``, moved into place afterwards.

    A failed write (a full disk, a writer that raises, encryption that fails)
    leaves the file that was already there untouched, and a protected document
    is never left in plain text on disk. The scratch name keeps the real
    extension last, because a format adapter chooses how to write by the
    extension it is handed.
    """
    scratch = destination.with_name(f".{destination.stem}.atbsave{destination.suffix}")
    try:
        yield scratch
        os.replace(scratch, destination)
    finally:
        if scratch.exists():
            try:
                scratch.unlink()
            except OSError:
                logger.warning("Could not remove the temporary file %s", scratch, exc_info=True)


def _original_source(session: DocumentSession, password: str | None) -> Path | bytes | None:
    """The package a lossless writer should start from.

    A protected file on disk is an encrypted container, not a ZIP, so the
    writer has to see the decrypted bytes instead of the path; otherwise the
    carry-over of unmodelled parts fails and a save of a protected document
    would drop them.
    """
    path = session.path
    if path is None or session.never_saved or not path.exists():
        return None
    if password is None:
        # Only a package can be carried over: a CSV, an old .xls, or a file that is
        # still encrypted although its password was just removed is not one.
        return path if is_package_file(path) else None
    from atboffice.model.crypto import open_source

    try:
        decrypted = open_source(path, password=password)
    except Exception:
        logger.exception("Could not re-read %s to carry over unmodelled parts", path)
        return None
    if decrypted.is_encrypted and decrypted.data is not None:
        return decrypted.data
    return path


def _encrypt_in_place(target: Path, password: str) -> None:
    """Encrypt a just-written package, as saving a protected document does."""
    from atboffice.vfs.crypto import encrypt_package

    target.write_bytes(encrypt_package(target.read_bytes(), passcode=password))


def close_session(
    session: DocumentSession | str,
    *,
    sessions: SessionManager | None = None,
) -> bool:
    """Close a session and forget it; returns whether one was open."""
    registry = sessions if sessions is not None else get_session_manager()
    session_id = session if isinstance(session, str) else session.session_id
    return registry.close(session_id)


def is_offscreen() -> bool:
    """Whether the current application is running on the offscreen platform."""
    app = QGuiApplication.instance()
    if not isinstance(app, QGuiApplication):
        # No GUI application yet: the environment says what one would get.
        return os.environ.get("QT_QPA_PLATFORM", "") == OFFSCREEN_PLATFORM
    return bool(app.platformName() == OFFSCREEN_PLATFORM)
