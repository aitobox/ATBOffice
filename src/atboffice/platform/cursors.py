# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Cross-platform cursor compatibility utilities.

Workarounds for known macOS Cocoa (libqcocoa) cursor crashes:
In macOS Cocoa and PySide6, certain Qt system cursor shapes like
``Qt.CursorShape.SizeAllCursor`` and ``Qt.CursorShape.WaitCursor``
trigger SIGTRAP (Trace/BPT trap: 5) or SIGSEGV inside Cocoa's event loop.
This module provides safe fallback mappings on macOS while preserving native
cursor shapes on Windows and Linux.
"""

from __future__ import annotations

import sys
from typing import Any

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QCursor, QHoverEvent
from PySide6.QtWidgets import QApplication, QStyle, QStyleOptionToolBar, QToolBar

# Mappings on macOS to avoid Cocoa trap/segfault
_MACOS_CURSOR_REPLACEMENTS: dict[Qt.CursorShape, Qt.CursorShape] = {
    Qt.CursorShape.SizeAllCursor: Qt.CursorShape.OpenHandCursor,
    Qt.CursorShape.WaitCursor: Qt.CursorShape.BusyCursor,
}


def get_safe_cursor(
    shape: Qt.CursorShape | QCursor,
    platform_name: str | None = None,
) -> Qt.CursorShape | QCursor:
    """Return a platform-safe cursor shape or QCursor.

    On macOS (Darwin), maps unstable cursor shapes (such as SizeAllCursor and
    WaitCursor) to safe alternatives (OpenHandCursor and BusyCursor).
    On other platforms, returns the cursor unmodified.

    Args:
        shape: Qt.CursorShape enum or QCursor instance.
        platform_name: Optional override for platform detection (default: sys.platform).

    Returns:
        A platform-safe Qt.CursorShape or QCursor.
    """
    current_platform = platform_name if platform_name is not None else sys.platform
    is_macos = current_platform == "darwin"

    if not is_macos:
        return shape

    if isinstance(shape, QCursor):
        underlying_shape = shape.shape()
        replacement = _MACOS_CURSOR_REPLACEMENTS.get(underlying_shape)
        if replacement is not None:
            return QCursor(replacement)
        return shape

    if isinstance(shape, Qt.CursorShape):
        return _MACOS_CURSOR_REPLACEMENTS.get(shape, shape)

    return shape


def set_safe_cursor(target: Any, shape: Qt.CursorShape | QCursor) -> None:
    """Safely apply a cursor to a QWidget, QGraphicsItem, or viewport.

    Args:
        target: Any object supporting ``setCursor()`` (e.g., QWidget, QGraphicsItem).
        shape: Desired cursor shape or QCursor.
    """
    if target is None:
        return
    safe_cursor = get_safe_cursor(shape)
    if hasattr(target, "setCursor"):
        target.setCursor(safe_cursor)


def safe_set_override_cursor(shape: Qt.CursorShape | QCursor) -> None:
    """Safely set the application override cursor with macOS protection."""
    safe_cursor = get_safe_cursor(shape)
    if isinstance(safe_cursor, Qt.CursorShape):
        QApplication.setOverrideCursor(QCursor(safe_cursor))
    else:
        QApplication.setOverrideCursor(safe_cursor)


def safe_restore_override_cursor() -> None:
    """Restore the application override cursor."""
    QApplication.restoreOverrideCursor()


def handle_toolbar_hover_move(
    toolbar: QToolBar,
    event: QHoverEvent,
    *,
    platform_name: str | None = None,
) -> bool:
    """Handle QToolBar HoverMove on macOS without triggering Qt's SizeAllCursor crash.

    Qt's C++ QToolBar::event() sets Qt.CursorShape.SizeAllCursor when hovering over
    SE_ToolBarHandle, which crashes in libqcocoa on Qt 6.11.0/6.11.1 (QTBUG-147602).
    """
    current_platform = platform_name if platform_name is not None else sys.platform
    if current_platform != "darwin":
        return False

    drag_rect_fn = getattr(toolbar, "drag_handle_rect", None)
    if callable(drag_rect_fn):
        handle_rect = drag_rect_fn()
    else:
        opt = QStyleOptionToolBar()
        toolbar.initStyleOption(opt)
        handle_rect = toolbar.style().subElementRect(
            QStyle.SubElement.SE_ToolBarHandle, opt, toolbar
        )
    if (
        toolbar.isMovable()
        and not toolbar.isFloating()
        and handle_rect.contains(event.position().toPoint())
    ):
        safe = get_safe_cursor(Qt.CursorShape.SizeAllCursor, platform_name=current_platform)
        safe_shape = safe if isinstance(safe, Qt.CursorShape) else safe.shape()
        if not toolbar.testAttribute(Qt.WidgetAttribute.WA_SetCursor) or (
            toolbar.cursor().shape() != safe_shape
        ):
            toolbar.setCursor(safe)
    elif toolbar.testAttribute(Qt.WidgetAttribute.WA_SetCursor):
        toolbar.unsetCursor()

    return True


class MacOSToolBarCursorFilter(QObject):
    """Application event filter intercepting QToolBar HoverMove events on macOS."""

    def __init__(
        self,
        parent: QObject | None = None,
        *,
        platform_name: str | None = None,
    ) -> None:
        super().__init__(parent)
        self._platform_name = platform_name

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        """Intercept HoverMove on QToolBar instances to prevent SizeAllCursor."""
        if (
            event.type() == QEvent.Type.HoverMove
            and isinstance(watched, QToolBar)
            and isinstance(event, QHoverEvent)
        ):
            return handle_toolbar_hover_move(
                watched,
                event,
                platform_name=self._platform_name,
            )
        return False


def install_macos_cursor_guard(
    app: QApplication,
    *,
    platform_name: str | None = None,
) -> MacOSToolBarCursorFilter | None:
    """Install the macOS toolbar hover cursor guard on ``app`` idempotently."""
    current_platform = platform_name if platform_name is not None else sys.platform
    if current_platform != "darwin":
        return None

    existing = getattr(app, "_macos_cursor_filter", None)
    if isinstance(existing, MacOSToolBarCursorFilter):
        return existing

    flt = MacOSToolBarCursorFilter(app, platform_name=current_platform)
    app.installEventFilter(flt)
    setattr(app, "_macos_cursor_filter", flt)
    return flt
