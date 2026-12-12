# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#614: every canvas edit that changes the model is one undo step and marks the deck."""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from atboffice.modules.presentation.models.shape import Shape
from atboffice.ui.shell.lectern_window import LecternWindow


@pytest.fixture
def win(qapp):
    window = LecternWindow()
    window.resize(1200, 800)
    window.show()
    ws = window.presentation_view.workspace
    slide = ws.current_slide
    slide.shapes[:] = [
        Shape(id="a", type="shape", geom="rect", x=100, y=100, w=80, h=60),
        Shape(id="b", type="shape", geom="ellipse", x=300, y=100, w=80, h=60),
    ]
    ws.scene.load_slide(slide)
    window.history.reset()
    window.set_modified(False)
    yield window
    window.set_modified(False)
    window.close()


def _settle(window: LecternWindow) -> None:
    QApplication.processEvents()
    QApplication.processEvents()
    window.history.flush()


def _steps(window: LecternWindow) -> int:
    return window.history.service.stack.count()


def test_geometry_change_outside_mouse_drag_is_one_undo_step(win):
    scene = win.presentation_view.workspace.scene
    item = scene.get_shape_item("a")
    item.model.crop = {"l": 0.1}  # any model edit an item reports with geometryChanged
    item.geometryChanged.emit()
    _settle(win)
    assert _steps(win) == 1
    assert win.is_modified is True


def test_loading_a_slide_does_not_mark_modified(win):
    ws = win.presentation_view.workspace
    ws.scene.load_slide(ws.current_slide)
    _settle(win)
    assert _steps(win) == 0
    assert win.is_modified is False


def test_chart_data_edit_is_undoable_and_marks_modified(win):
    from atboffice.modules.presentation.chart.model import ChartData
    from atboffice.modules.presentation.views.chart_item import ChartGraphicsItem

    ws = win.presentation_view.workspace
    chart = Shape(id="c", type="graphicFrame", x=50, y=50, w=300, h=200)
    chart.chart = ChartData.create_sample().to_dict()
    ws.current_slide.shapes.append(chart)
    ws.scene.load_slide(ws.current_slide)
    win.history.reset()
    win.set_modified(False)
    item = ws.scene.get_shape_item("c")
    assert isinstance(item, ChartGraphicsItem)
    data = ChartData.from_dict(chart.chart)
    data.title = "Edited"
    item.set_chart_data(data)
    _settle(win)
    assert win.is_modified is True
    assert _steps(win) == 1
    win.history.service.undo()
    restored = win.presentation_view.workspace.current_slide
    c = next(s for s in restored.shapes if s.id == "c")
    assert ChartData.from_dict(c.chart).title != "Edited"


def test_delete_with_nothing_selected_records_nothing(win):
    view = win.presentation_view.workspace.canvas_view
    view.scene().clearSelection()
    view.setFocus()
    QTest.keyClick(view, Qt.Key.Key_Delete)
    _settle(win)
    assert _steps(win) == 0
    assert win.is_modified is False
    assert len(win.presentation_view.workspace.current_slide.shapes) == 2


def test_arrow_nudges_coalesce_into_one_undo_step(win):
    view = win.presentation_view.workspace.canvas_view
    scene = view.scene()
    scene.get_shape_item("a").setSelected(True)
    view.setFocus()
    for _ in range(3):
        QTest.keyClick(view, Qt.Key.Key_Right)
        _settle(win)
    assert scene.get_shape_item("a").model.x == pytest.approx(103.0)
    assert _steps(win) == 1
    win.history.service.undo()
    a = next(s for s in win.presentation_view.workspace.current_slide.shapes if s.id == "a")
    assert a.x == pytest.approx(100.0)


def test_tab_cycles_shapes_and_escape_deselects(win):
    view = win.presentation_view.workspace.canvas_view
    scene = view.scene()
    scene.clearSelection()
    view.setFocus()
    QTest.keyClick(view, Qt.Key.Key_Tab)
    assert [it.model.id for it in scene.selected_shape_items()] == ["a"]
    QTest.keyClick(view, Qt.Key.Key_Tab)
    assert [it.model.id for it in scene.selected_shape_items()] == ["b"]
    QTest.keyClick(view, Qt.Key.Key_Backtab, Qt.KeyboardModifier.ShiftModifier)
    assert [it.model.id for it in scene.selected_shape_items()] == ["a"]
    QTest.keyClick(view, Qt.Key.Key_Escape)
    assert scene.selected_shape_items() == []
    assert view.hasFocus()


def test_press_without_release_does_not_silence_later_edits(win):
    scene = win.presentation_view.workspace.scene
    scene._press_fingerprint = scene.geometry_fingerprint()  # release went elsewhere
    scene.load_slide(scene.slide)
    item = scene.get_shape_item("b")
    item.model.flip_h = True
    item.geometryChanged.emit()
    _settle(win)
    assert _steps(win) == 1
