# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Unit tests for platform-specific cursor adaptation."""

import sys

from PySide6.QtCore import QEvent, QObject, QPointF, Qt
from PySide6.QtGui import QCursor, QHoverEvent
from PySide6.QtWidgets import (
    QApplication,
    QMainWindow,
    QStyle,
    QStyleOptionToolBar,
    QToolBar,
    QWidget,
)

from atboffice.modules.writer.views import float_edit
from atboffice.platform.cursors import (
    MacOSToolBarCursorFilter,
    get_safe_cursor,
    handle_toolbar_hover_move,
    install_macos_cursor_guard,
    safe_restore_override_cursor,
    safe_set_override_cursor,
    set_safe_cursor,
)


class TestPlatformCursors:
    def test_macos_cursor_mapping(self) -> None:
        # SizeAllCursor must map to OpenHandCursor on macOS
        safe_size_all = get_safe_cursor(Qt.CursorShape.SizeAllCursor, platform_name="darwin")
        assert safe_size_all == Qt.CursorShape.OpenHandCursor

        # WaitCursor must map to BusyCursor on macOS
        safe_wait = get_safe_cursor(Qt.CursorShape.WaitCursor, platform_name="darwin")
        assert safe_wait == Qt.CursorShape.BusyCursor

        # Other standard cursors must remain unchanged
        for shape in [
            Qt.CursorShape.ArrowCursor,
            Qt.CursorShape.PointingHandCursor,
            Qt.CursorShape.CrossCursor,
            Qt.CursorShape.SplitHCursor,
            Qt.CursorShape.SplitVCursor,
        ]:
            assert get_safe_cursor(shape, platform_name="darwin") == shape

    def test_non_macos_cursor_preservation(self) -> None:
        # On Linux/Windows, shapes should not be altered
        for plat in ["linux", "win32"]:
            for shape in [
                Qt.CursorShape.SizeAllCursor,
                Qt.CursorShape.WaitCursor,
                Qt.CursorShape.ArrowCursor,
            ]:
                assert get_safe_cursor(shape, platform_name=plat) == shape

    def test_qcursor_instance_handling(self, qapp: QApplication) -> None:
        # Handling when QCursor object is passed
        cursor_size_all = QCursor(Qt.CursorShape.SizeAllCursor)
        safe_cursor = get_safe_cursor(cursor_size_all, platform_name="darwin")
        assert isinstance(safe_cursor, QCursor)
        assert safe_cursor.shape() == Qt.CursorShape.OpenHandCursor

        cursor_arrow = QCursor(Qt.CursorShape.ArrowCursor)
        safe_arrow = get_safe_cursor(cursor_arrow, platform_name="darwin")
        assert safe_arrow.shape() == Qt.CursorShape.ArrowCursor

    def test_set_safe_cursor(self, qapp: QApplication) -> None:
        widget = QWidget()
        set_safe_cursor(widget, Qt.CursorShape.SizeAllCursor)
        is_darwin = sys.platform == "darwin"
        expected_shape = (
            Qt.CursorShape.OpenHandCursor if is_darwin else Qt.CursorShape.SizeAllCursor
        )
        assert widget.cursor().shape() == expected_shape

    def test_safe_override_cursor(self, qapp: QApplication) -> None:
        safe_set_override_cursor(Qt.CursorShape.WaitCursor)
        expected_shape = (
            Qt.CursorShape.BusyCursor if sys.platform == "darwin" else Qt.CursorShape.WaitCursor
        )
        assert QApplication.overrideCursor().shape() == expected_shape
        safe_restore_override_cursor()
        assert QApplication.overrideCursor() is None

    def test_handle_toolbar_hover_move_darwin_and_non_darwin(self, qapp: QApplication) -> None:
        win = QMainWindow()
        tb = QToolBar("Test", win)
        tb.setMovable(True)
        tb.addAction("A")
        win.addToolBar(tb)
        win.resize(300, 200)
        win.show()
        qapp.processEvents()

        opt = QStyleOptionToolBar()
        tb.initStyleOption(opt)
        handle_rect = tb.style().subElementRect(QStyle.SubElement.SE_ToolBarHandle, opt, tb)
        center = QPointF(handle_rect.center())
        gcenter = QPointF(tb.mapToGlobal(handle_rect.center()))
        inside_ev = QHoverEvent(QEvent.Type.HoverMove, center, gcenter, center)
        outside = QPointF(handle_rect.right() + 30, center.y())
        goutside = QPointF(tb.mapToGlobal(outside.toPoint()))
        outside_ev = QHoverEvent(QEvent.Type.HoverMove, outside, goutside, outside)

        # Non-darwin platforms leave Qt default handling untouched
        for plat in ("linux", "win32"):
            assert handle_toolbar_hover_move(tb, inside_ev, platform_name=plat) is False

        # Darwin maps handle hover to OpenHandCursor (never SizeAllCursor)
        assert handle_toolbar_hover_move(tb, inside_ev, platform_name="darwin") is True
        assert tb.cursor().shape() == Qt.CursorShape.OpenHandCursor

        # Moving outside handle unsets cursor back to ArrowCursor
        assert handle_toolbar_hover_move(tb, outside_ev, platform_name="darwin") is True
        assert tb.cursor().shape() == Qt.CursorShape.ArrowCursor

        # Non-movable toolbar unsets cursor even inside handle rect
        tb.setCursor(Qt.CursorShape.OpenHandCursor)
        tb.setMovable(False)
        assert handle_toolbar_hover_move(tb, inside_ev, platform_name="darwin") is True
        assert tb.cursor().shape() == Qt.CursorShape.ArrowCursor

        win.close()

    def test_install_macos_cursor_guard(self, qapp: QApplication) -> None:
        target = QObject()
        for plat in ("linux", "win32"):
            assert install_macos_cursor_guard(target, platform_name=plat) is None  # type: ignore[arg-type]

        flt1 = install_macos_cursor_guard(target, platform_name="darwin")  # type: ignore[arg-type]
        assert isinstance(flt1, MacOSToolBarCursorFilter)
        flt2 = install_macos_cursor_guard(target, platform_name="darwin")  # type: ignore[arg-type]
        assert flt2 is flt1

        if sys.platform == "darwin":
            assert isinstance(
                getattr(qapp, "_macos_cursor_filter", None),
                MacOSToolBarCursorFilter,
            )

    def test_float_edit_cursor_for_safe_on_macos(self) -> None:
        assert float_edit.cursor_for(None) == get_safe_cursor(Qt.CursorShape.SizeAllCursor)
        assert float_edit.cursor_for("nw") == Qt.CursorShape.SizeFDiagCursor
