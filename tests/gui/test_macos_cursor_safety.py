# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Tests for macOS safe cursor adaptation in GridViewport and ObjectLayer."""

import sys

import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QHoverEvent, QMouseEvent
from PySide6.QtWidgets import QApplication, QMainWindow, QStyle, QStyleOptionToolBar, QToolBar

from atboffice.modules.spreadsheet.models.sheet_model import (
    SheetDataModel,
)
from atboffice.modules.spreadsheet.views.grid_viewport import GridViewport, HitZone
from atboffice.modules.spreadsheet.views.object_layer import (
    AnchorType,
    FloatingObject,
    HandleType,
    SpreadsheetObjectLayer,
)
from atboffice.platform.cursors import get_safe_cursor
from atboffice.ui.components.toolbar import OfficeToolBar


@pytest.fixture
def viewport(qapp: QApplication) -> GridViewport:
    model = SheetDataModel()
    vp = GridViewport(model=model)
    vp.resize(800, 600)
    return vp


def test_grid_viewport_border_safe_cursor(viewport: GridViewport) -> None:
    """Hovering over selection border must use safe cursor (OpenHandCursor on macOS)."""
    viewport.selection.select_cell(1, 1)
    viewport.selection.extend_to(2, 2)

    pr = viewport.selection.primary_range
    sx = viewport.horizontalScrollBar().value()
    sy = viewport.verticalScrollBar().value()
    x1 = viewport.row_header_width + viewport.geometry_mapper.col_pos(pr.min_c) - sx
    x2 = viewport.row_header_width + viewport.geometry_mapper.col_pos(pr.max_c + 1) - sx
    y1 = viewport.col_header_height + viewport.geometry_mapper.row_pos(pr.min_r) - sy
    mid_x = (x1 + x2) // 2

    hit = viewport.hit_test(mid_x, y1)
    assert hit.zone == HitZone.BORDER

    hover = QMouseEvent(
        QMouseEvent.Type.MouseMove,
        QPointF(mid_x, y1),
        QPointF(mid_x, y1),
        Qt.MouseButton.NoButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    viewport.mouseMoveEvent(hover)

    expected = get_safe_cursor(Qt.CursorShape.SizeAllCursor)
    actual = viewport.viewport().cursor().shape()
    assert actual == expected

    if sys.platform == "darwin":
        assert actual == Qt.CursorShape.OpenHandCursor
        assert actual != Qt.CursorShape.SizeAllCursor


def test_grid_viewport_drag_border_safe_cursor(viewport: GridViewport) -> None:
    """Starting range border drag must use safe cursor (OpenHandCursor on macOS)."""
    viewport.selection.select_cell(1, 1)
    viewport.selection.extend_to(2, 2)

    pr = viewport.selection.primary_range
    sx = viewport.horizontalScrollBar().value()
    sy = viewport.verticalScrollBar().value()
    x1 = viewport.row_header_width + viewport.geometry_mapper.col_pos(pr.min_c) - sx
    y1 = viewport.col_header_height + viewport.geometry_mapper.row_pos(pr.min_r) - sy
    grab_x = x1 + 10

    press = QMouseEvent(
        QMouseEvent.Type.MouseButtonPress,
        QPointF(grab_x, y1),
        QPointF(grab_x, y1),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    viewport.mousePressEvent(press)
    assert viewport.is_dragging
    assert viewport._drag_mode == HitZone.BORDER

    expected = get_safe_cursor(Qt.CursorShape.SizeAllCursor)
    actual = viewport.viewport().cursor().shape()
    assert actual == expected

    if sys.platform == "darwin":
        assert actual == Qt.CursorShape.OpenHandCursor
        assert actual != Qt.CursorShape.SizeAllCursor


def test_object_layer_body_safe_cursor(qapp: QApplication) -> None:
    """Hovering over object body must use safe cursor (OpenHandCursor on macOS)."""
    model = SheetDataModel(name="TestSheet")
    layer = SpreadsheetObjectLayer(model=model)
    layer.resize(800, 600)

    obj = FloatingObject(
        id=1,
        name="Shape1",
        anchor_type=AnchorType.ABSOLUTE,
        abs_rect=(100, 100, 150, 150),
    )
    layer.add_object(obj)
    layer.select_object(obj)

    # Center of object is (175, 175) -> HandleType.BODY
    hit_obj, handle = layer.hit_test(175, 175)
    assert hit_obj == obj
    assert handle == HandleType.BODY

    hover = QMouseEvent(
        QMouseEvent.Type.MouseMove,
        QPointF(175, 175),
        QPointF(175, 175),
        Qt.MouseButton.NoButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    layer.mouseMoveEvent(hover)

    expected = get_safe_cursor(Qt.CursorShape.SizeAllCursor)
    actual = layer.cursor().shape()
    assert actual == expected

    if sys.platform == "darwin":
        assert actual == Qt.CursorShape.OpenHandCursor
        assert actual != Qt.CursorShape.SizeAllCursor


def test_office_toolbar_handle_hover_and_drag_safe_cursor(qapp: QApplication) -> None:
    """Hovering and dragging OfficeToolBar handle must never set SizeAllCursor on macOS."""
    win = QMainWindow()
    tb = OfficeToolBar("Test", win)
    tb.add_office_action("Action1")
    win.addToolBar(tb)
    win.resize(400, 300)
    win.show()
    qapp.processEvents()

    opt = QStyleOptionToolBar()
    tb.initStyleOption(opt)
    hr = tb.style().subElementRect(QStyle.SubElement.SE_ToolBarHandle, opt, tb)
    cx, cy = hr.center().x(), hr.center().y()
    gcenter = QPointF(tb.mapToGlobal(hr.center()))

    hover_in = QHoverEvent(
        QEvent.Type.HoverMove,
        QPointF(cx, cy),
        gcenter,
        QPointF(cx, cy),
    )
    qapp.sendEvent(tb, hover_in)
    expected = get_safe_cursor(Qt.CursorShape.SizeAllCursor)
    assert tb.cursor().shape() == expected
    if sys.platform == "darwin":
        assert tb.cursor().shape() == Qt.CursorShape.OpenHandCursor
        assert tb.cursor().shape() != Qt.CursorShape.SizeAllCursor

    grip_center = tb.grip_handle.geometry().center()
    ggrip = QPointF(tb.mapToGlobal(grip_center))
    hover_grip = QHoverEvent(
        QEvent.Type.HoverMove, QPointF(grip_center), ggrip, QPointF(grip_center)
    )
    qapp.sendEvent(tb, hover_grip)
    assert tb.cursor().shape() == expected

    outside = QPointF(hr.right() + 30, cy)
    goutside = QPointF(tb.mapToGlobal(outside.toPoint()))
    hover_out = QHoverEvent(QEvent.Type.HoverMove, outside, goutside, outside)
    qapp.sendEvent(tb, hover_out)
    assert tb.cursor().shape() == Qt.CursorShape.ArrowCursor

    press = QMouseEvent(
        QEvent.Type.MouseButtonPress,
        QPointF(cx, cy),
        gcenter,
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    qapp.sendEvent(tb, press)
    for dx in (2, 40, 80):
        pt = QPointF(cx + dx, cy + dx)
        gpt = QPointF(tb.mapToGlobal(pt.toPoint()))
        move = QMouseEvent(
            QEvent.Type.MouseMove,
            pt,
            gpt,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        qapp.sendEvent(tb, move)
        if sys.platform == "darwin":
            assert tb.cursor().shape() != Qt.CursorShape.SizeAllCursor

    end_pt = QPointF(cx + 80, cy + 80)
    end_gpt = QPointF(tb.mapToGlobal(end_pt.toPoint()))
    release = QMouseEvent(
        QEvent.Type.MouseButtonRelease,
        end_pt,
        end_gpt,
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    qapp.sendEvent(tb, release)
    qapp.processEvents()
    win.close()


def test_plain_qtoolbar_protected_by_app_filter(qapp: QApplication) -> None:
    """Plain QToolBar must also be protected by ATBApplication's MacOSToolBarCursorFilter."""
    win = QMainWindow()
    tb = QToolBar("Plain", win)
    tb.setMovable(True)
    tb.addAction("Action1")
    win.addToolBar(tb)
    win.resize(400, 300)
    win.show()
    qapp.processEvents()

    opt = QStyleOptionToolBar()
    tb.initStyleOption(opt)
    hr = tb.style().subElementRect(QStyle.SubElement.SE_ToolBarHandle, opt, tb)
    center = QPointF(hr.center())
    gcenter = QPointF(tb.mapToGlobal(hr.center()))

    hover_in = QHoverEvent(QEvent.Type.HoverMove, center, gcenter, center)
    qapp.sendEvent(tb, hover_in)
    assert tb.cursor().shape() == get_safe_cursor(Qt.CursorShape.SizeAllCursor)
    if sys.platform == "darwin":
        assert tb.cursor().shape() == Qt.CursorShape.OpenHandCursor
        assert tb.cursor().shape() != Qt.CursorShape.SizeAllCursor
    win.close()
