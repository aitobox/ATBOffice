# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Core window lifecycle manager, extension dispatcher, and coordinator."""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import TYPE_CHECKING, Any, overload

import shiboken6
from PySide6.QtCore import QObject, QTimer
from PySide6.QtWidgets import QApplication

from atboffice.core.app import ATBApplication
from atboffice.core.recent_files import RecentFilesManager
from atboffice.model.formats import (
    PRESENTATION_EXTENSIONS,
    SPREADSHEET_EXTENSIONS,
    WRITER_EXTENSIONS,
)

if TYPE_CHECKING:
    from atboffice.ui.shell.base_window import BaseOfficeWindow

logger = logging.getLogger(__name__)


class WindowManager(QObject):
    """Central singleton managing window lifecycle, routing, and auto-resurrection."""

    _instance: WindowManager | None = None

    # Extension routing lookup tables. The Model layer owns the built-in lists
    # (``atboffice.model.formats``); these names stay as the shell's view of
    # them so file dialogs and drop targets keep working unchanged.
    QUIRE_EXTENSIONS: frozenset[str] = frozenset(WRITER_EXTENSIONS)
    LEDGER_EXTENSIONS: frozenset[str] = frozenset(SPREADSHEET_EXTENSIONS)
    LECTERN_EXTENSIONS: frozenset[str] = frozenset(PRESENTATION_EXTENSIONS)

    # Maps a Model-layer document kind onto the editor that opens it.
    APP_TYPE_BY_KIND: dict[str, str] = {
        "writer": "quire",
        "spreadsheet": "ledger",
        "presentation": "lectern",
    }

    # Open failures that mean the file itself is unusable, so its Recent Files entry
    # is dropped. A cancelled password prompt keeps the entry.
    RECENT_FAILURE_REASONS: frozenset[str] = frozenset({"missing", "unreadable", "rejected"})

    def __init__(self, parent: QObject | None = None) -> None:
        """Initialize WindowManager instance."""
        super().__init__(parent)
        self._start_center: BaseOfficeWindow | None = None
        self._active_windows: set[BaseOfficeWindow] = set()
        # Closed windows kept alive until control returns to the event loop, so their
        # wrappers are never destroyed while Qt is still inside QWidget::close().
        self._closing_windows: list[BaseOfficeWindow] = []
        self.recent_files: RecentFilesManager = RecentFilesManager()
        self._is_quitting: bool = False

        if WindowManager._instance is None:
            WindowManager._instance = self

    @classmethod
    def get_instance(cls) -> WindowManager:
        """Return the global WindowManager singleton instance."""
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    @classmethod
    def reset_instance(cls) -> None:
        """Reset the singleton instance (useful for clean unit testing)."""
        cls._instance = None

    @property
    def start_center(self) -> BaseOfficeWindow | None:
        """Return the start center window instance if created."""
        self._forget_deleted_start_center()
        return self._start_center

    def _forget_deleted_start_center(self) -> None:
        """Drop the Start Center reference once Qt has deleted the window."""
        if self._start_center is not None and not shiboken6.isValid(self._start_center):
            self._start_center = None

    @property
    def active_windows(self) -> set[BaseOfficeWindow]:
        """Return a copy of the active document windows set."""
        return set(self._active_windows)

    def refresh_recovery_intervals(self, minutes: int) -> None:
        """Apply updated autosave interval (in minutes) to all active editor windows."""
        clamped_min = max(1, min(60, int(minutes)))
        interval_ms = clamped_min * 60 * 1000
        for win in list(self._active_windows):
            rec_svc = getattr(win, "recovery_service", None)
            if rec_svc is not None and getattr(win, "recovery_suffix", None):
                rec_svc.set_interval(interval_ms)

    @classmethod
    def document_extensions(cls) -> frozenset[str]:
        """Every extension one of the editors opens, registered plugins included."""
        from atboffice.model.formats import get_format_registry

        registry = get_format_registry()
        known = {
            ext for kind, _app in cls.APP_TYPE_BY_KIND.items() for ext in registry.extensions(kind)
        }
        return (
            frozenset(known) | cls.QUIRE_EXTENSIONS | cls.LEDGER_EXTENSIONS | cls.LECTERN_EXTENSIONS
        )

    def detect_app_type(self, path: str | Path) -> str:
        """Determine module routing key from file extension and content header.

        Asks the Model layer's :class:`~atboffice.model.formats.FormatRegistry`,
        so a format adapter — including a third-party one registered under the
        ``atboffice.formats`` entry-point group — decides what opens the file
        instead of a hardcoded extension list here.

        Args:
            path: Target file path or filename.

        Returns:
            One of 'quire', 'ledger', 'lectern', or 'generic'. A kind a plugin
            introduces that no editor claims routes to 'generic'.
        """
        if not path:
            return "generic"

        from atboffice.model.formats import get_format_registry

        kind = get_format_registry().detect_kind(path)
        return self.APP_TYPE_BY_KIND.get(kind or "", "generic")

    def show_start_center(self) -> BaseOfficeWindow:
        """Create or reveal and raise the Start Center window."""
        self._forget_deleted_start_center()
        if self._start_center is None:
            try:
                from atboffice.ui.shell.start_center import StartCenterWindow

                self._start_center = StartCenterWindow()
                self._start_center.window_closed.connect(self._retarget_main_window)
            except Exception:
                logger.exception("Failed to initialize StartCenterWindow")
                raise

        # Refresh recent files view if the window supports it
        if hasattr(self._start_center, "refresh_recent_files"):
            try:
                self._start_center.refresh_recent_files()
            except Exception as exc:
                logger.warning("Error refreshing start center recents: %s", exc)

        self._start_center.show()
        self._start_center.raise_()
        self._start_center.activateWindow()
        return self._start_center

    def _hide_start_center(self, exclude: Any | None = None) -> None:
        """Hide the Start Center once another document window is visible."""
        self._forget_deleted_start_center()
        if (
            self._start_center is not None
            and self._start_center is not exclude
            and self._start_center.isVisible()
        ):
            self._start_center.hide()

    def _present_window(self, win: BaseOfficeWindow) -> None:
        """Show and activate ``win`` before hiding the Start Center.

        On macOS, hiding the Start Center before the new window is shown leaves the app
        with zero visible windows and can drop key-window activation after a native file
        dialog (#1342).
        """
        win.show()
        win.raise_()
        win.activateWindow()
        self._hide_start_center(exclude=win)
        if hasattr(win, "schedule_focus_document"):
            win.schedule_focus_document()

    def register_window(
        self,
        win: BaseOfficeWindow,
        *,
        hide_start_center: bool = True,
    ) -> None:
        """Register an active document window and connect its close signal.

        Args:
            win: Active document window to register.
            hide_start_center: Whether to hide the Start Center immediately.
        """
        if win is self._start_center:
            return

        if win not in self._active_windows:
            self._active_windows.add(win)
            try:
                win.window_closed.connect(self.unregister_window)
            except (TypeError, RuntimeError):
                pass  # Already connected to this window.

        if hide_start_center:
            self._hide_start_center(exclude=win)

    def unregister_window(self, win: Any) -> None:
        """Unregister a closed window and resurrect Start Center if active windows reach 0.

        Args:
            win: Window instance being closed.
        """
        from atboffice.core.diagnostics import record_action

        record_action("unregister_window", "window_manager", {"win": type(win).__name__})
        was_active = win in self._active_windows
        if was_active:
            self._active_windows.remove(win)
            try:
                win.window_closed.disconnect(self.unregister_window)
            except (TypeError, RuntimeError):
                pass  # Never connected, or the window is already deleted.
            self._defer_release(win)

        if was_active and not self._is_quitting and len(self._active_windows) == 0:
            self.show_start_center()

        self._retarget_main_window(win)

    def _defer_release(self, win: Any) -> None:
        """Hold a strong reference to ``win`` until the next event-loop iteration."""
        if win in self._closing_windows:
            return
        self._closing_windows.append(win)

        def release(w: Any = win) -> None:
            try:
                self._closing_windows.remove(w)
            except ValueError:
                pass  # The window was not waiting to close.

        QTimer.singleShot(0, self, release)

    def _retarget_main_window(self, closed: Any) -> None:
        """Point the application's main window at a live window after ``closed`` goes away."""
        app = QApplication.instance()
        if not isinstance(app, ATBApplication) or app._main_window is not closed:
            return
        replacement: Any | None = next(iter(self._active_windows), None)
        if replacement is None and self._start_center is not closed:
            replacement = self._start_center
        app._main_window = replacement

    def find_window_for_path(self, path: str | Path) -> BaseOfficeWindow | None:
        """Return the open document window already editing ``path``, if any.

        The session registry answers first, because it knows about documents a
        window has not been built for yet (one an agent opened headlessly has no
        window at all, and opening it in the GUI attaches to that session rather
        than reading the file twice).
        """
        session = self.find_session_for_path(path)
        attached = self._live_window(session)
        if attached is not None:
            return attached

        key = self._path_key(path)
        for win in list(self._active_windows):
            if not shiboken6.isValid(win) or getattr(win, "_is_closed", False):
                continue
            current = getattr(win, "current_file_path", None)
            if current is not None and self._path_key(current) == key:
                return win
        return None

    @staticmethod
    def _live_window(session: Any | None) -> BaseOfficeWindow | None:
        """The session's window, when it is still a usable one.

        A window whose C++ side is gone, or one that is already closing, is not
        somewhere a document can be shown, so it reads as no window at all.
        """
        if session is None:
            return None
        try:
            window = session.window
            if window is None or not shiboken6.isValid(window):
                return None
            if getattr(window, "_is_closed", False):
                return None
        except Exception:
            logger.debug("Could not read a session's window", exc_info=True)
            return None
        return window  # type: ignore[no-any-return]

    @staticmethod
    def find_session_for_path(path: str | Path) -> Any | None:
        """The open document session for ``path``, windowed or headless."""
        try:
            from atboffice.control.session import get_session_manager

            return get_session_manager().find_by_path(Path(path))
        except Exception:
            logger.exception("Could not query the document sessions for %s", path)
            return None

    def open_session_window(self, session: Any, app_type: str | None = None) -> BaseOfficeWindow:
        """Show an already-open document session in a window.

        This is how an agent's ``show_document`` brings a headless session onto
        the screen: the window adopts the session's own model, so the person and
        the agent go on editing one document with one undo history, instead of
        the file being read a second time.

        Raises:
            RuntimeError: The session already has a window, or this editor
                cannot adopt a model built elsewhere.
        """
        existing = self._live_window(session)
        if existing is not None:
            self._activate_window(existing)
            return existing
        if session.has_window:
            # The window is gone but the session still points at it; a document
            # whose window was destroyed can be shown again.
            session.detach_window()

        kind = str(getattr(session, "kind", "") or "")
        resolved = app_type or self.APP_TYPE_BY_KIND.get(kind, "")
        if not resolved:
            raise RuntimeError(f"No editor window shows a {kind or 'unknown'} document")

        win = self._create_window(resolved)
        try:
            if not win.adopt_document_model(session.model):
                raise RuntimeError(
                    f"The {resolved} window cannot yet show a document opened outside it"
                )
            win.current_file_path = session.path
            win._session = session
            session.attach_window(win)
            win._session_hook_remover = session.add_before_command_hook(
                lambda _session: win.flush_pending_edits()
            )
            # The person sees what the agent does next, and saves the document
            # with the protection it was opened with.
            win._session_observer_remover = session.add_observer(win._on_session_change)
            win._package_password = session.package_password
            win._ensure_agent_indicator()
            history = win.undo_service()
            if history is not None:
                session.history = history
            # Quire and Lectern record edits through their view, which the session
            # must know before the next command runs.
            win.ensure_session()
            win.update_window_title()
            win.set_modified(session.dirty)
        except Exception:
            win._session = None
            win.close()
            win.deleteLater()
            raise

        self.register_window(win, hide_start_center=False)
        self._present_window(win)
        return win

    @staticmethod
    def _path_key(path: str | Path) -> str:
        """Normalise a path so the same file compares equal however it was spelled."""
        try:
            resolved = Path(path).resolve()
        except OSError:
            resolved = Path(path).absolute()
        return os.path.normcase(str(resolved))

    @staticmethod
    def _activate_window(win: BaseOfficeWindow) -> None:
        """Bring an existing window to the front."""
        if win.isMinimized():
            win.showNormal()
        else:
            win.show()
        win.raise_()
        win.activateWindow()
        if hasattr(win, "schedule_focus_document"):
            win.schedule_focus_document()

    @staticmethod
    def _create_window(app_type: str) -> BaseOfficeWindow:
        """Construct an empty editor window of ``app_type``."""
        win: BaseOfficeWindow
        try:
            if app_type == "ledger":
                from atboffice.ui.shell.ledger_window import LedgerWindow

                win = LedgerWindow(file_path=None)
            elif app_type == "lectern":
                from atboffice.ui.shell.lectern_window import LecternWindow

                win = LecternWindow(file_path=None)
            else:
                from atboffice.ui.shell.quire_window import QuireWindow

                win = QuireWindow(file_path=None)
        except Exception:
            logger.exception("Failed to initialize the %s window", app_type)
            raise
        return win

    def _discard_failed_window(self, win: BaseOfficeWindow, path: Path) -> None:
        """Dispose of a window whose file could not be opened and fix Recent Files."""
        reason = getattr(win, "last_open_failure", None)
        if reason in self.RECENT_FAILURE_REASONS:
            try:
                self.recent_files.remove_file(path)
            except Exception:
                logger.warning("Could not remove %s from the recent files", path, exc_info=True)
            if self._start_center is not None and hasattr(
                self._start_center, "refresh_recent_files"
            ):
                try:
                    self._start_center.refresh_recent_files()
                except Exception:
                    logger.warning("Could not refresh the Start Center recents", exc_info=True)
        win.set_modified(False)
        win.close()
        win.deleteLater()

    def _open_editor(
        self,
        app_type: str,
        path: str | Path | None,
        template_id: str | None,
    ) -> BaseOfficeWindow | None:
        """Open ``path`` (or a new document) in an editor window of ``app_type``.

        A file that is already open activates its window instead of opening a second
        copy. A file that fails to open leaves no window behind and returns ``None``.
        """
        if path is not None:
            existing = self.find_window_for_path(path)
            if existing is not None:
                self._activate_window(existing)
                return existing

        win = self._create_window(app_type)

        if template_id is not None:
            win.load_template(template_id)

        if path is not None:
            resolved = Path(path).resolve()
            opened = win.open_file(path)
            if not opened or win.current_file_path != resolved:
                self._discard_failed_window(win, resolved)
                return None
            self.recent_files.add_file(resolved, app_type)

        self.register_window(win, hide_start_center=False)
        self._present_window(win)
        return win

    @overload
    def open_quire(self, path: None = None, template_id: str | None = None) -> BaseOfficeWindow: ...
    @overload
    def open_quire(
        self, path: str | Path, template_id: str | None = None
    ) -> BaseOfficeWindow | None: ...
    def open_quire(
        self,
        path: str | Path | None = None,
        template_id: str | None = None,
    ) -> BaseOfficeWindow | None:
        """Open a Quire word processor window.

        Args:
            path: Optional document file path to load.
            template_id: Optional template ID to initialize the document with.

        Returns:
            The Quire window showing ``path``, or ``None`` if the file failed to open.
        """
        return self._open_editor("quire", path, template_id)

    @overload
    def open_ledger(
        self, path: None = None, template_id: str | None = None
    ) -> BaseOfficeWindow: ...
    @overload
    def open_ledger(
        self, path: str | Path, template_id: str | None = None
    ) -> BaseOfficeWindow | None: ...
    def open_ledger(
        self,
        path: str | Path | None = None,
        template_id: str | None = None,
    ) -> BaseOfficeWindow | None:
        """Open a Ledger spreadsheet window.

        Args:
            path: Optional spreadsheet file path to load.
            template_id: Optional template ID to initialize the spreadsheet with.

        Returns:
            The Ledger window showing ``path``, or ``None`` if the file failed to open.
        """
        return self._open_editor("ledger", path, template_id)

    @overload
    def open_lectern(
        self, path: None = None, template_id: str | None = None
    ) -> BaseOfficeWindow: ...
    @overload
    def open_lectern(
        self, path: str | Path, template_id: str | None = None
    ) -> BaseOfficeWindow | None: ...
    def open_lectern(
        self,
        path: str | Path | None = None,
        template_id: str | None = None,
    ) -> BaseOfficeWindow | None:
        """Open a Lectern presentation window.

        Args:
            path: Optional presentation file path to load.
            template_id: Optional template ID to initialize the presentation with.

        Returns:
            The Lectern window showing ``path``, or ``None`` if the file failed to open.
        """
        return self._open_editor("lectern", path, template_id)

    def open_template(
        self,
        template_id: str,
        app: str | None = None,
    ) -> BaseOfficeWindow:
        """Open a new document window initialized from a registered template.

        Args:
            template_id: Identifier of the template to open.
            app: Optional application hint ('quire', 'ledger', 'lectern').

        Returns:
            The created and registered window initialized with the template.
        """
        from atboffice.core.templates import TemplateRegistry

        reg = TemplateRegistry.get_instance()
        tpl = reg.get(template_id, app=app)
        target_app = tpl.app.lower() if tpl else (app.lower() if app else "quire")
        if target_app == "ledger":
            return self.open_ledger(template_id=template_id)
        if target_app == "lectern":
            return self.open_lectern(template_id=template_id)
        return self.open_quire(template_id=template_id)

    def open_recovery_draft(self, path: str | Path) -> BaseOfficeWindow | None:
        """Restore a crash-recovery draft into a new window of the matching editor."""
        app_type = self.detect_app_type(path)
        if app_type == "ledger":
            win = self.open_ledger()
        elif app_type == "lectern":
            win = self.open_lectern()
        else:
            win = self.open_quire()
        if not win.restore_recovery_draft(path):
            win.set_modified(False)
            win.close()
            return None
        return win

    def open_file_auto(self, path: str | Path) -> BaseOfficeWindow | None:
        """Open a file with appropriate office window based on its extension.

        Args:
            path: Target document path.

        Returns:
            The window showing the document (an existing one if the file is already
            open), or ``None`` if the file failed to open.
        """
        if Path(path).suffix.lower() == ".atbw":
            # A Ledger workspace (View > Save Workspace): reopen its workbooks.
            from atboffice.ui.shell.ledger_window_ops import open_workspace

            try:
                windows = open_workspace(path)
            except ValueError:
                logger.warning("Not an ATBOffice workspace: %s", path, exc_info=True)
                return None
            return windows[0] if windows else None
        app_type = self.detect_app_type(path)
        if app_type == "ledger":
            return self.open_ledger(path)
        if app_type == "lectern":
            return self.open_lectern(path)
        return self.open_quire(path)

    def quit_application(self) -> bool:
        """Check all modified windows and quit the application if approved.

        Returns:
            True if application quit cleanly, False if cancelled by user.
        """
        windows_to_check = list(self._active_windows)

        # First pass: check unsaved modifications with atomic cancel
        for win in windows_to_check:
            if win.is_modified:
                if not win.maybe_save_prompt():
                    # User clicked Cancel; abort exit immediately
                    return False

        # All windows saved or discarded; proceed with shutdown
        self._is_quitting = True

        for win in windows_to_check:
            win.set_modified(False)
            self.unregister_window(win)
            win.close()

        if self._start_center is not None:
            self._start_center.close()
            self._start_center = None

        app = QApplication.instance()
        if app is not None:
            app.quit()

        return True
