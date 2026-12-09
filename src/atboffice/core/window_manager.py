# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Core window lifecycle manager, extension dispatcher, and coordinator."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QObject, QTimer
from PySide6.QtWidgets import QApplication

from atboffice.core.app import ATBApplication
from atboffice.core.recent_files import RecentFilesManager

if TYPE_CHECKING:
    from atboffice.ui.shell.base_window import BaseOfficeWindow

logger = logging.getLogger(__name__)


class WindowManager(QObject):
    """Central singleton managing window lifecycle, routing, and auto-resurrection."""

    _instance: WindowManager | None = None

    # Extension routing lookup tables
    QUIRE_EXTENSIONS: frozenset[str] = frozenset(
        {
            ".docx",
            ".docm",
            ".dotx",
            ".doc",
            ".dot",
            ".odt",
            ".rtf",
            ".txt",
            ".md",
            ".markdown",
            ".html",
            ".htm",
        }
    )
    LEDGER_EXTENSIONS: frozenset[str] = frozenset(
        {".xlsx", ".xlsm", ".xltx", ".xls", ".xlt", ".csv", ".tsv", ".xml", ".xmlss", ".ods"}
    )
    LECTERN_EXTENSIONS: frozenset[str] = frozenset(
        {".pptx", ".pptm", ".ppsx", ".potx", ".ppt", ".pps", ".pot", ".odp"}
    )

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
        return self._start_center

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

    def detect_app_type(self, path: str | Path) -> str:
        """Determine module routing key from file extension and content header.

        Args:
            path: Target file path or filename.

        Returns:
            One of 'quire', 'ledger', 'lectern', or 'generic'.
        """
        if not path:
            return "generic"

        p = Path(path)
        ext = p.suffix.lower()

        # Content sniffing for XML/HTML disguised files (.xml, .xls, .xlt, .doc, .dot)
        if ext in {".xml", ".xls", ".xlt", ".doc", ".dot"} and p.exists() and p.is_file():
            try:
                with open(p, "rb") as f:
                    head_bytes = f.read(512)
                if head_bytes.startswith(b"\xef\xbb\xbf"):
                    head_bytes = head_bytes[3:]
                stripped = head_bytes.lstrip()
                if stripped.startswith((b"<", b"\xff\xfe<\x00", b"\xfe\xff\x00<")):
                    head_text = head_bytes.decode("utf-8", errors="ignore").lower()
                    if (
                        "urn:schemas-microsoft-com:office:spreadsheet" in head_text
                        or "excel.sheet" in head_text
                        or "<workbook" in head_text
                        or "<ss:workbook" in head_text
                    ):
                        return "ledger"
                    if (
                        "word.document" in head_text
                        or "<w:worddocument" in head_text
                        or "<html" in head_text
                        or "<!doctype html" in head_text
                    ):
                        return "quire"
            except Exception:
                pass

        if ext in self.QUIRE_EXTENSIONS:
            return "quire"
        if ext in self.LEDGER_EXTENSIONS:
            return "ledger"
        if ext in self.LECTERN_EXTENSIONS:
            return "lectern"
        return "generic"

    def show_start_center(self) -> BaseOfficeWindow:
        """Create or reveal and raise the Start Center window."""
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

    def register_window(self, win: BaseOfficeWindow) -> None:
        """Register an active document window and connect its close signal.

        Args:
            win: Active document window to register.
        """
        if win is self._start_center:
            return

        if win not in self._active_windows:
            self._active_windows.add(win)
            try:
                win.window_closed.connect(self.unregister_window)
            except (TypeError, RuntimeError):
                pass

        # Hide start center when a document window is displayed
        if (
            self._start_center is not None
            and self._start_center is not win
            and self._start_center.isVisible()
        ):
            self._start_center.hide()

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
                pass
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
                pass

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

    def open_quire(
        self,
        path: str | Path | None = None,
        template_id: str | None = None,
    ) -> BaseOfficeWindow:
        """Open a Quire word-processing window.

        Args:
            path: Optional document file path to load.
            template_id: Optional template ID to initialize the document with.

        Returns:
            The created and registered Quire window.
        """
        win: BaseOfficeWindow
        try:
            from atboffice.ui.shell.quire_window import QuireWindow

            win = QuireWindow(file_path=None)
        except Exception:
            logger.exception("Failed to initialize QuireWindow")
            raise

        if template_id is not None:
            win.load_template(template_id)

        if path is not None:
            resolved = Path(path).resolve()
            opened = win.open_file(path)
            if opened and win.current_file_path == resolved:
                self.recent_files.add_file(resolved, "quire")

        self.register_window(win)
        win.show()
        win.raise_()
        win.activateWindow()
        return win

    def open_ledger(
        self,
        path: str | Path | None = None,
        template_id: str | None = None,
    ) -> BaseOfficeWindow:
        """Open a Ledger spreadsheet window.

        Args:
            path: Optional spreadsheet file path to load.
            template_id: Optional template ID to initialize the spreadsheet with.

        Returns:
            The created and registered Ledger window.
        """
        win: BaseOfficeWindow
        try:
            from atboffice.ui.shell.ledger_window import LedgerWindow

            win = LedgerWindow(file_path=None)
        except Exception:
            logger.exception("Failed to initialize LedgerWindow")
            raise

        if template_id is not None:
            win.load_template(template_id)

        if path is not None:
            resolved = Path(path).resolve()
            opened = win.open_file(path)
            if opened and win.current_file_path == resolved:
                self.recent_files.add_file(resolved, "ledger")

        self.register_window(win)
        win.show()
        win.raise_()
        win.activateWindow()
        return win

    def open_lectern(
        self,
        path: str | Path | None = None,
        template_id: str | None = None,
    ) -> BaseOfficeWindow:
        """Open a Lectern presentation window.

        Args:
            path: Optional presentation file path to load.
            template_id: Optional template ID to initialize the presentation with.

        Returns:
            The created and registered Lectern window.
        """
        win: BaseOfficeWindow
        try:
            from atboffice.ui.shell.lectern_window import LecternWindow

            win = LecternWindow(file_path=None)
        except Exception:
            logger.exception("Failed to initialize LecternWindow")
            raise

        if template_id is not None:
            win.load_template(template_id)

        if path is not None:
            resolved = Path(path).resolve()
            opened = win.open_file(path)
            if opened and win.current_file_path == resolved:
                self.recent_files.add_file(resolved, "lectern")

        self.register_window(win)
        win.show()
        win.raise_()
        win.activateWindow()
        return win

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

    def open_file_auto(self, path: str | Path) -> BaseOfficeWindow:
        """Open a file with appropriate office window based on its extension.

        Args:
            path: Target document path.

        Returns:
            The created and registered document window.
        """
        app_type = self.detect_app_type(path)
        if app_type == "quire":
            return self.open_quire(path)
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
