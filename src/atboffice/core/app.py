# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Application entry point and macOS native event dispatcher."""

from __future__ import annotations

import ctypes
import logging
import os
import sys
from typing import Any

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QFileOpenEvent, QGuiApplication
from PySide6.QtWidgets import QApplication

logger = logging.getLogger(__name__)


def _set_windows_app_user_model_id(app_id: str = "com.aitobox.atboffice") -> None:
    """Set explicit Windows AppUserModelID so taskbar pins use the app's own icon."""
    if sys.platform != "win32":
        return
    windll = getattr(ctypes, "windll", None)
    if windll is None:
        return
    try:
        windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
    except Exception:
        logger.debug("Failed to set Windows AppUserModelID", exc_info=True)


class ATBApplication(QApplication):
    """Custom QApplication providing High-DPI configuration and macOS file dispatch."""

    file_open_requested = Signal(str)

    def __init__(self, argv: list[str] | None = None) -> None:
        _set_windows_app_user_model_id()
        # Configure High DPI scaling policy before Qt constructs display surfaces
        QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
            Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
        )
        super().__init__(argv if argv is not None else sys.argv)
        from atboffice.core.distribution import is_mas_build

        if is_mas_build():
            self.setOrganizationName("AiToBox")
            self.setOrganizationDomain("aitobox.com")
            self.setApplicationName("atboffice")
            self.setApplicationDisplayName("ATBOffice")
        else:
            self.setApplicationName("ATBOffice")
            self.setOrganizationName("ATBOffice")

        from atboffice.resources.icons import get_app_icon

        app_icon = get_app_icon()
        if not app_icon.isNull():
            self.setWindowIcon(app_icon)

        self._pending_files: list[str] = []
        self._main_window: Any | None = None

        from atboffice.core.diagnostics import drain_event_loop

        self.aboutToQuit.connect(drain_event_loop)

        from atboffice.mcp.lifecycle import shut_down

        self.aboutToQuit.connect(shut_down)

        from atboffice.utils.font_registry import register_bundled_fonts

        register_bundled_fonts()

        # The same light Luna look on every platform, whatever the system
        # theme; the saved theme is applied later by the startup settings.
        from atboffice.ui.styles.luna_2003 import apply_application_look

        apply_application_look(self)

        from atboffice.platform.cursors import install_macos_cursor_guard

        install_macos_cursor_guard(self)

        from atboffice.core.i18n import get_i18n_manager

        get_i18n_manager().ensure_qt_translator()

    @property
    def pending_files(self) -> list[str]:
        """Return a copy of the pending file queue."""
        return list(self._pending_files)

    def register_main_window(self, window: Any) -> None:
        """Register the primary active window and flush pending file open events."""
        self._main_window = window
        while self._pending_files:
            file_path = self._pending_files.pop(0)
            if hasattr(window, "open_file"):
                window.open_file(file_path)

    def event(self, event: QEvent) -> bool:
        """Intercept application-level events including macOS QFileOpenEvent."""
        if event.type() == QEvent.Type.FileOpen:
            file_path = ""
            if isinstance(event, QFileOpenEvent):
                file_path = event.file()
                if not file_path and event.url().isValid():
                    file_path = event.url().toLocalFile()

            if file_path:
                self.file_open_requested.emit(file_path)
                if self._main_window is not None and hasattr(self._main_window, "open_file"):
                    self._main_window.open_file(file_path)
                else:
                    self._pending_files.append(file_path)
                event.accept()
                return True

        return super().event(event)


def ensure_gui_application(
    argv: list[str] | None = None,
    *,
    platform: str | None = None,
) -> QGuiApplication:
    """Return a ``QGuiApplication`` for GUI-free work, creating one if needed.

    Headless Control and Model code needs ``QFontMetrics`` (writer layout and
    slide rendering both measure text), which a bare ``QCoreApplication`` cannot
    provide, but it must not bring the widget layer with its Start Center,
    recovery prompts and autosave timers. ``QGuiApplication`` is the middle
    ground.

    An application the caller already made is returned untouched, whatever its
    class: a real GUI session and pytest's own application both satisfy a
    headless caller, and ``platform`` is only honoured when this function is the
    one creating the application, because the platform plugin cannot be changed
    once Qt has chosen it.
    """
    existing = QGuiApplication.instance()
    if existing is not None:
        if isinstance(existing, QGuiApplication):
            return existing
        raise RuntimeError(
            "A QCoreApplication without GUI support already exists; font metrics "
            "are unavailable in this process."
        )
    if platform:
        os.environ.setdefault("QT_QPA_PLATFORM", platform)
    return QGuiApplication(argv if argv is not None else [])


def create_application(argv: list[str] | None = None) -> ATBApplication:
    """Create the ATBApplication, or return the one that already exists.

    Only one QApplication can exist per process, and the suite relies on the
    ATBApplication behavior (file-open events, fonts, the Luna look), so a
    plain QApplication created by someone else is an error.
    """
    existing = QApplication.instance()
    if existing is None:
        return ATBApplication(argv)
    if isinstance(existing, ATBApplication):
        return existing
    raise RuntimeError(
        "A plain QApplication already exists; create the application with "
        "atboffice.core.app.create_application() instead."
    )
