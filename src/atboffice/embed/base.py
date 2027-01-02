# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""What the three embedded editors have in common: files, signals, find and formatting."""

from __future__ import annotations

import logging
import os
import shutil
from abc import ABCMeta, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any, Literal

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QKeyEvent, QKeySequence
from PySide6.QtWidgets import QVBoxLayout, QWidget

from atboffice.core.i18n import safe_tr
from atboffice.core.undo import UndoService
from atboffice.embed.probe import UNSUPPORTED, EmbedCapabilities, probe, writer_for
from atboffice.model.crypto import (
    ENCRYPTABLE_SUFFIXES,
    DecryptedSource,
    EncryptedPackageError,
    PasswordCancelled,
    PasswordProvider,
    PasswordRequiredError,
    open_source,
)
from atboffice.model.formats import ReadResult, UnsupportedFormatError
from atboffice.vfs.crypto import InvalidPasswordError

logger = logging.getLogger(__name__)

Alignment = Literal["left", "center", "right", "justify"]

#: A provider that answers with the same wrong password this often is not a person retyping it.
_SAME_WRONG_PASSWORD = 3


class EmbedMode(str, Enum):  # noqa: UP042 - part of the published interface
    """Whether the document can be changed."""

    READ_ONLY = "read_only"
    BASIC_EDIT = "basic_edit"


@dataclass(frozen=True)
class EmbedConfig:
    """How an embedded editor looks and what it allows.

    Attributes:
        mode: Show the document only, or allow basic editing.
        theme: Colour theme of the editor's own widgets.
        style: Interface style of the editor's own widgets.
        show_rulers: Show the rulers of a word-processing document.
        show_formula_bar: Show the formula bar of a workbook.
        disable_spellcheck: Draw no spelling marks in this editor.
    """

    mode: EmbedMode = EmbedMode.READ_ONLY
    theme: str = "blue"
    style: str = "classic"
    show_rulers: bool = False
    show_formula_bar: bool = True
    disable_spellcheck: bool = True


# -- files -----------------------------------------------------------------------------


def _retry_password(
    attempt: Callable[[PasswordProvider | None], Any], provider: PasswordProvider | None
) -> Any:
    """Run ``attempt`` with ``provider``, again after every wrong password it gives."""
    given: list[str | None] = []

    def ask(name: str) -> str | None:
        assert provider is not None
        given.append(provider(name))
        return given[-1]

    while True:
        try:
            return attempt(ask if provider is not None else None)
        except InvalidPasswordError:
            last = given[-_SAME_WRONG_PASSWORD:]
            if not given or (len(last) == _SAME_WRONG_PASSWORD and len(set(last)) == 1):
                raise


def _open_with_password_retry(
    path: str | Path,
    *,
    password: str | None = None,
    password_provider: PasswordProvider | None = None,
) -> DecryptedSource:
    """Unlock ``path`` if it is protected, asking ``password_provider`` until it fits.

    ``password`` is tried first. :func:`~atboffice.model.crypto.open_source` asks only once;
    a person who mistypes gets another go.

    Raises:
        InvalidPasswordError: ``password`` is wrong and nobody can be asked, or the provider
            keeps giving the same wrong one.
        PasswordCancelled: The provider returned None.
        PasswordRequiredError: There is neither a password nor a provider.
        EncryptedPackageError: The container is damaged or of an unknown kind.
    """
    file = Path(path)
    if password is not None:
        try:
            return open_source(file, password=password)
        except InvalidPasswordError:
            if password_provider is None:
                raise
    source: DecryptedSource = _retry_password(
        lambda provider: open_source(file, provider), password_provider
    )
    return source


def _atomic_save(
    destination: Path, write: Callable[[Path], Any], *, password: str | None = None
) -> bytes | None:
    """Write a file next to ``destination`` and move it into place once it is complete.

    When ``write`` or the encryption fails, the file that was there stays as it was. With a
    ``password``, a format that can be protected is encrypted before it is moved; its plain
    bytes are returned, for the next save to start from.
    """
    from atboffice.control.runtime import scratch_file

    destination = Path(os.path.realpath(destination))  # a link keeps pointing at the file
    destination.parent.mkdir(parents=True, exist_ok=True)
    plain: bytes | None = None
    with scratch_file(destination) as scratch:
        write(scratch)
        if password and destination.suffix.lower() in ENCRYPTABLE_SUFFIXES:
            from atboffice.vfs.crypto import encrypt_package

            plain = scratch.read_bytes()
            scratch.write_bytes(encrypt_package(plain, passcode=password))
        if destination.exists():
            shutil.copymode(destination, scratch)
    return plain


def _failure_text(error: Exception, path: Path) -> str:
    """What to tell the person when ``path`` could not be opened."""
    if isinstance(error, InvalidPasswordError):
        return safe_tr("密码不正确，无法打开文档。")
    if isinstance(error, (PasswordRequiredError, PasswordCancelled)):
        return safe_tr("此文档受密码保护，需要输入密码才能打开。")
    if isinstance(error, FileNotFoundError):
        return safe_tr("找不到指定的文件：{path}").replace("{path}", str(path))
    if isinstance(error, EncryptedPackageError):
        return safe_tr("无法打开文件“{name}”：文件已损坏或无法读取。").replace("{name}", path.name)
    return safe_tr("无法打开 {0}：{1}", path.name, str(error))


# -- the widget ------------------------------------------------------------------------


class _WidgetMeta(ABCMeta, type(QWidget)):  # type: ignore[misc]
    """Lets a ``QWidget`` declare abstract methods."""


class OfficeEmbedWidget(QWidget, metaclass=_WidgetMeta):
    """One document in a host's window. Create it with :func:`create_embed_widget`.

    Problems while opening a file are reported by :attr:`load_failed`; the document shown
    before stays. Every editing method does nothing in ``READ_ONLY`` mode.
    """

    #: ``{"path", "kind", "adapter_id", "warnings", "metadata"}`` of the file now shown.
    document_loaded = Signal(dict)
    #: Why a file could not be opened, in the person's language.
    load_failed = Signal(str)
    #: Whether there are changes that are not saved. An entry still being typed into a cell or
    #: a shape is announced once it is finished; :meth:`is_dirty` counts it at once.
    dirty_changed = Signal(bool)
    #: The path a document was saved to.
    saved = Signal(str)
    zoom_changed = Signal(float)
    #: ``"Page 2 / 10"``, the name of the active sheet, or ``"3 / 12"`` for a slide.
    page_or_sheet_changed = Signal(str)
    #: ``bold``, ``italic``, ``underline``, ``font_family``, ``font_size``, ``alignment``,
    #: ``can_undo`` and ``can_redo`` where the caret or selection is.
    selection_format_changed = Signal(dict)

    #: Views use this widget as their window (``atboffice.core.editor_window``).
    is_editor_root = True

    KIND: str = ""

    def __init__(self, config: EmbedConfig | None = None, parent: QWidget | None = None) -> None:
        missing = getattr(type(self), "__abstractmethods__", None)
        if missing:  # Shiboken's own __new__ does not check
            raise TypeError(f"{type(self).__name__} lacks {', '.join(sorted(missing))}")
        super().__init__(parent)
        self.config = config or EmbedConfig()
        # Read by the views inside (``active_theme_and_style``).
        self.current_theme: str = self.config.theme
        self.current_style: str = self.config.style
        self._path: Path | None = None
        self._model: Any = None
        self._caps: EmbedCapabilities = UNSUPPORTED
        self._password: str | None = None
        self._package: bytes | None = None  # decrypted bytes of a protected file
        self._dirty = False
        self._unrecorded = False  # changed by something that leaves no undo step
        # An edit may report its change before or after it records the undo step.
        self._step_may_follow = False
        self._step_taken = False  # recorded since the event loop last ran
        self._cleaned = False
        self._find_key: tuple[str, bool] | None = None
        self._find_at: Any = None
        self._last_place: str | None = None
        self._last_format: dict[str, Any] | None = None
        self._format_timer = QTimer(self)
        self._format_timer.setSingleShot(True)
        self._format_timer.timeout.connect(self._emit_format)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(0)

    # -- what each editor supplies -------------------------------------------------------

    @abstractmethod
    def undo_service(self) -> UndoService:
        """The undo history of the document."""

    @abstractmethod
    def _read(
        self, source: DecryptedSource, password: str | None, provider: PasswordProvider | None
    ) -> ReadResult:
        """Read the document from ``source``."""

    @abstractmethod
    def _show(self, model: Any) -> None:
        """Show ``model`` in place of the document shown so far."""

    @abstractmethod
    def _write(self, target: Path) -> None:
        """Write the document to ``target``."""

    @abstractmethod
    def _place(self) -> str:
        """The text of :attr:`page_or_sheet_changed`."""

    @abstractmethod
    def _format(self) -> dict[str, Any]:
        """The formatting part of :attr:`selection_format_changed`."""

    @abstractmethod
    def _matches(self, options: Any) -> list[Any]:
        """Every match of ``options`` in reading order."""

    @abstractmethod
    def _focus_match(self, match: Any) -> None:
        """Show and select ``match``."""

    @abstractmethod
    def set_zoom(self, factor: float) -> None:
        """Show the document at ``factor`` times its size."""

    @abstractmethod
    def zoom_in(self) -> None:
        """One step larger."""

    @abstractmethod
    def zoom_out(self) -> None:
        """One step smaller."""

    @abstractmethod
    def copy_selection(self) -> None:
        """Copy what is selected to the clipboard."""

    @abstractmethod
    def _cut(self) -> None: ...

    @abstractmethod
    def _paste(self) -> None: ...

    @abstractmethod
    def _set_run_format(self, name: str, value: Any) -> None:
        """Set ``bold``, ``italic``, ``underline``, ``font_family`` or ``font_size``."""

    @abstractmethod
    def _set_alignment(self, alignment: Alignment) -> None: ...

    def _finish_input(self) -> None:
        """Take in text that is still being typed, before the document is saved.

        Raises:
            ValueError: What was typed cannot be accepted.
        """

    def _has_pending_input(self) -> bool:
        """Whether something was typed that is not part of the document yet."""
        return False

    def _release(self) -> None:
        """Stop timers and give up resources of the document."""

    # -- opening and saving --------------------------------------------------------------

    def load_file(
        self,
        path: str | Path,
        *,
        password: str | None = None,
        password_provider: PasswordProvider | None = None,
    ) -> None:
        """Open ``path``; :attr:`document_loaded` or :attr:`load_failed` tells how it went.

        Args:
            path: The file to open.
            password: The password of a protected file, when it is known.
            password_provider: Asked for a password with the file's name, again after a wrong
                one, until it returns None to give up.
        """
        file = Path(path)
        try:
            if not file.is_file():
                raise FileNotFoundError(str(file))
            caps = probe(file, office_only=False)
            if caps.kind != self.KIND:
                raise UnsupportedFormatError(safe_tr("不支持的旧版二进制文件格式。"))
            source = _open_with_password_retry(
                file, password=password, password_provider=password_provider
            )
            result = self._read(source, password, password_provider)
            self._replace_model(result.model)
        except Exception as error:
            # Whatever a damaged file makes a reader raise, the host only has to show it.
            expected = (InvalidPasswordError, PasswordRequiredError, PasswordCancelled)
            logger.info("Could not open %s", file, exc_info=not isinstance(error, expected))
            self.load_failed.emit(_failure_text(error, file))
            return
        self._path, self._caps = file, caps
        self._password = source.password or result.metadata.get("password")
        self._package = source.data
        self._find_key = self._find_at = None
        self.undo_service().clear()
        self.undo_service().set_clean()
        self._unrecorded = self._step_may_follow = self._step_taken = False
        self._last_place = self._last_format = None
        self._sync_dirty()
        self.document_loaded.emit(
            {
                "path": str(file),
                "kind": caps.kind,
                "adapter_id": caps.adapter_id,
                "warnings": [safe_tr(warning, file.name) for warning in result.warnings],
                "metadata": {k: v for k, v in result.metadata.items() if k != "password"},
            }
        )
        self._emit_place()
        self._note_selection()

    def _current_model(self) -> Any:
        """The document now shown, None before the first."""
        return self._model

    def _replace_model(self, model: Any) -> None:
        """Show ``model``; if that fails, show the document from before again."""
        before, changed = self._current_model(), self.is_dirty()
        try:
            self._show(model)
        except Exception:
            if before is not None:
                self._show(before)
                self._unrecorded = changed  # its undo steps are gone, its changes are not
                self._step_may_follow = False
                self._sync_dirty()
            raise
        self._model = model

    def save(self, target: str | Path | None = None) -> Path:
        """Save the document, in place or as ``target``, and return where it is now.

        A protected document stays protected with its password where the format allows it.
        Parts of an Office package that the editors do not know are kept.

        Raises:
            PermissionError: The editor is read-only.
            ValueError: No document is open, its format cannot be written and no ``target``
                was given, or ``target`` has an extension that cannot be written.
            OSError: The file could not be written; an existing one is unchanged.
        """
        if self.is_read_only():
            raise PermissionError("The document is open read-only")
        if self._path is None:
            raise ValueError("No document is open")
        if target is None and not self.can_save_in_place():
            suffix = self._path.suffix
            hint = self._caps.suggested_save_ext
            raise ValueError(f"{suffix} files cannot be written; save as {hint} instead")
        destination = Path(target).expanduser().absolute() if target is not None else self._path
        if writer_for(self.KIND, destination) is None:
            raise UnsupportedFormatError(f"Cannot save as {destination.suffix or destination}")
        self._finish_input()
        self._package = _atomic_save(destination, self._write, password=self._password)
        if destination.suffix.lower() not in ENCRYPTABLE_SUFFIXES:
            self._password = None  # the document is not protected any more
        self._path = destination
        self._caps = probe(destination, office_only=False)
        self._unrecorded = False
        self.undo_service().set_clean()
        self._sync_dirty()
        self.saved.emit(str(destination))
        return destination

    def _original_package(self) -> Path | bytes | None:
        """The package on disk, for writers that carry its unknown parts over."""
        from atboffice.vfs.opc import is_package_file

        if self._package is not None:
            return self._package
        if self._path is None or not is_package_file(self._path):
            return None
        return self._path

    def is_dirty(self) -> bool:
        """Whether there are changes that are not saved."""
        return self._dirty or (not self.is_read_only() and self._has_pending_input())

    def can_save_in_place(self) -> bool:
        """Whether :meth:`save` works without a target."""
        return self._path is not None and self._caps.can_write and not self.is_read_only()

    def capabilities(self) -> EmbedCapabilities:
        """What can be done with the open file."""
        return self._caps

    def is_read_only(self) -> bool:
        return self.config.mode is not EmbedMode.BASIC_EDIT

    def cleanup(self) -> None:
        """Stop timers and give back embedded fonts. Call it before dropping the widget.

        The editor shows its document but changes nothing from here on. Calling it again
        does nothing.
        """
        if self._cleaned:
            return
        self._cleaned = True
        self._format_timer.stop()
        try:
            self.undo_service().changed.disconnect(self._on_history_changed)
            self.undo_service().stack.cleanChanged.disconnect(self._on_clean_changed)
        except (RuntimeError, TypeError):
            logger.debug("The undo history was not connected", exc_info=True)
        self._release()

    # -- state the views report ------------------------------------------------------------

    def set_modified(self, modified: bool = True) -> None:
        """Called by the views, as on an editor window, when they changed the document."""
        if self.is_read_only():
            return
        recorded = self._step_taken or self.undo_service().is_replaying
        if modified and not recorded and not self._unrecorded:
            self._unrecorded = self._step_may_follow = True
            QTimer.singleShot(0, self, self._end_turn)
        self._sync_dirty()

    def _end_turn(self) -> None:
        self._step_may_follow = self._step_taken = False

    def _connect_history(self) -> None:
        history = self.undo_service()
        history.changed.connect(self._on_history_changed)
        # A full history keeps its index when it takes a step, and only this tells.
        history.stack.cleanChanged.connect(self._on_clean_changed)

    def _on_clean_changed(self, _clean: bool) -> None:
        self._sync_dirty()

    def _on_history_changed(self) -> None:
        if not self.undo_service().is_replaying:
            if self._step_may_follow:
                self._unrecorded = self._step_may_follow = False
            self._step_taken = True
            QTimer.singleShot(0, self, self._end_turn)
        self._sync_dirty()
        self._note_selection()

    def _sync_dirty(self) -> None:
        dirty = self._unrecorded or not self.undo_service().is_clean()
        if dirty != self._dirty:
            self._dirty = dirty
            self.dirty_changed.emit(dirty)

    def _emit_place(self, *_args: Any) -> None:
        if self._path is None:
            return
        place = self._place()
        if place != self._last_place:
            self._last_place = place
            self.page_or_sheet_changed.emit(place)

    def _note_selection(self, *_args: Any) -> None:
        """Report the formatting at the selection once the current event is over."""
        if not self._cleaned:
            self._format_timer.start(0)

    def _emit_format(self) -> None:
        if self._path is None:
            return
        state = {**self._format(), "can_undo": self.can_undo(), "can_redo": self.can_redo()}
        if state != self._last_format:
            self._last_format = state
            self.selection_format_changed.emit(dict(state))

    # -- viewing ---------------------------------------------------------------------------

    def reset_zoom(self) -> None:
        """Back to the size a document opens with."""
        self.set_zoom(1.0)

    # The published interface calls it find; QWidget.find(), a static look-up of native window
    # ids, is not used on an editor.
    def find(  # type: ignore[override]
        self, query: str, *, forward: bool = True, case_sensitive: bool = False
    ) -> tuple[int, int]:
        """Go to the next (or previous) match of ``query``, wrapping around at the end.

        Returns:
            The match's position, counted from 0, and the number of matches, or ``(-1, 0)``
            when there is none.
        """
        from atboffice.core.search import SearchOptions

        if not query or self._path is None:
            self.clear_find()
            return -1, 0
        matches = self._matches(SearchOptions(text=query, match_case=case_sensitive))
        if not matches:
            self.clear_find()
            return -1, 0
        keys = [(match.target_id, match.start) for match in matches]
        again = self._find_key == (query, case_sensitive) and self._find_at in keys
        if again:
            index = (keys.index(self._find_at) + (1 if forward else -1)) % len(keys)
        else:
            index = 0 if forward else len(keys) - 1
        self._find_key, self._find_at = (query, case_sensitive), keys[index]
        self._focus_match(matches[index])
        return index, len(matches)

    def clear_find(self) -> None:
        """Forget the last search; the next one starts at the beginning."""
        self._find_key = self._find_at = None

    # -- basic editing -----------------------------------------------------------------------

    def can_undo(self) -> bool:
        return not self.is_read_only() and self.undo_service().can_undo()

    def can_redo(self) -> bool:
        return not self.is_read_only() and self.undo_service().can_redo()

    def undo(self) -> None:
        if not self._locked():
            self.undo_service().undo()

    def redo(self) -> None:
        if not self._locked():
            self.undo_service().redo()

    def cut(self) -> None:
        if not self._locked():
            self._cut()

    def paste(self) -> None:
        if not self._locked():
            self._paste()

    def set_bold(self, enabled: bool) -> None:
        self._format_run("bold", bool(enabled))

    def set_italic(self, enabled: bool) -> None:
        self._format_run("italic", bool(enabled))

    def set_underline(self, enabled: bool) -> None:
        self._format_run("underline", bool(enabled))

    def set_font_family(self, family: str) -> None:
        if family:
            self._format_run("font_family", str(family))

    def set_font_size(self, size_pt: float) -> None:
        if size_pt > 0:
            self._format_run("font_size", float(size_pt))

    def set_alignment(self, alignment: Alignment) -> None:
        if alignment not in ("left", "center", "right", "justify"):
            raise ValueError(f"Unknown alignment {alignment!r}")
        if not self._locked():
            self._set_alignment(alignment)
            self._note_selection()

    def _locked(self) -> bool:
        return self._cleaned or self._path is None or self.is_read_only()

    def _format_run(self, name: str, value: Any) -> None:
        if not self._locked():
            self._set_run_format(name, value)
            self._note_selection()

    # -- keys a window's menus would handle -----------------------------------------------------

    def _handle_shortcuts_of(self, view: QWidget) -> None:
        """Give ``view`` the clipboard, undo and font keys, which a menu usually provides."""
        view.installEventFilter(self)

    def _shortcut(self, event: QKeyEvent) -> Callable[[], Any] | None:
        keys = QKeySequence.StandardKey
        if event.matches(keys.Copy):
            return self.copy_selection
        if self.is_read_only():
            return None
        for key, run in (
            (keys.Cut, self.cut),
            (keys.Paste, self.paste),
            (keys.Undo, self.undo),
            (keys.Redo, self.redo),
            (keys.Bold, lambda: self.set_bold(not self._format()["bold"])),
            (keys.Italic, lambda: self.set_italic(not self._format()["italic"])),
            (keys.Underline, lambda: self.set_underline(not self._format()["underline"])),
        ):
            if event.matches(key):
                return run
        return None

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        kind = event.type()
        if kind in (QEvent.Type.KeyPress, QEvent.Type.ShortcutOverride) and not self._cleaned:
            assert isinstance(event, QKeyEvent)
            run = self._shortcut(event)
            if run is not None:
                event.accept()  # ours, before a shortcut of the host's window
                if kind == QEvent.Type.KeyPress:
                    run()
                return True
        return super().eventFilter(watched, event)


def create_embed_widget(
    path: str | Path,
    *,
    config: EmbedConfig | None = None,
    parent: QWidget | None = None,
    office_only: bool = True,
) -> OfficeEmbedWidget:
    """The embedded editor for the kind of document ``path`` is. It does not open it yet.

    The theme of ``config`` is applied to the returned widget alone. Text, Markdown, CSV and
    HTML files are refused unless ``office_only`` is False, as by :func:`probe`.

    Raises:
        UnsupportedFormatError: No embedded editor opens ``path``.
    """
    from atboffice.ui.styles.luna_2003 import apply_luna_theme

    cfg = config or EmbedConfig()
    kind = probe(path, office_only=office_only).kind
    widget: OfficeEmbedWidget
    if kind == "writer":
        from atboffice.embed.writer_embed import WriterEmbedWidget

        widget = WriterEmbedWidget(cfg, parent)
    elif kind == "spreadsheet":
        from atboffice.embed.spreadsheet_embed import SpreadsheetEmbedWidget

        widget = SpreadsheetEmbedWidget(cfg, parent)
    elif kind == "presentation":
        from atboffice.embed.presentation_embed import PresentationEmbedWidget

        widget = PresentationEmbedWidget(cfg, parent)
    else:
        raise UnsupportedFormatError(f"No embedded editor opens {Path(path).name}")
    widget.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    apply_luna_theme(widget, cfg.theme, cfg.style)
    return widget
