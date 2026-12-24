# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#528: floating object clipboard, Format Object size/anchor, drag, inline text, XLSX."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from atboffice.drawing.shape_gallery import SHAPE_GALLERY
from atboffice.modules.spreadsheet.dialogs.format_object_dialog import FormatObjectDialog
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.modules.spreadsheet.views.object_layer import (
    AnchorType,
    CellAnchorPoint,
    FloatingObject,
    object_sheet_rect,
)
from atboffice.ui.shell.ledger_window import LedgerWindow


@pytest.fixture
def win(qapp: QApplication) -> Iterator[LedgerWindow]:
    w = LedgerWindow()
    w.resize(1000, 700)
    w.show()
    w.set_modified(False)
    yield w
    w.set_modified(False)
    w.close()
    w.deleteLater()


def _shape(**kw: object) -> FloatingObject:
    base = dict(
        id=1,
        name="Box",
        kind="rect",
        anchor_type=AnchorType.TWO_CELL,
        from_point=CellAnchorPoint(col=1, row=1),
        to_point=CellAnchorPoint(col=3, row=4),
    )
    base.update(kw)
    return FloatingObject(**base)  # type: ignore[arg-type]


def _mouse(kind: QMouseEvent.Type, pos: QPoint, buttons: Qt.MouseButton) -> QMouseEvent:
    return QMouseEvent(
        kind,
        QPointF(pos),
        QPointF(pos),
        Qt.MouseButton.LeftButton,
        buttons,
        Qt.KeyboardModifier.NoModifier,
    )


def test_cut_then_paste_with_nothing_selected(win: LedgerWindow) -> None:
    view = win.spreadsheet_view
    layer = view.object_layer
    obj = _shape()
    layer.add_object(obj)
    layer.select_object(obj)
    view.model.set_cell_value(0, 0, "cell")

    win.action_registry.trigger_action("cut")
    assert view.model.drawings == []
    assert layer.selected_object is None

    view.selection.select_cell(0, 0)
    win.action_registry.trigger_action("paste")
    assert len(view.model.drawings) == 1
    assert view.model.drawings[0].name == "Box"  # Cut + Paste moves it back
    assert view.model.get_cell_value(0, 0) == "cell"  # no cell paste happened

    view.grid.undo()
    assert view.model.drawings == []
    view.grid.undo()
    assert len(view.model.drawings) == 1


def test_copy_cells_replaces_copied_object(win: LedgerWindow) -> None:
    view = win.spreadsheet_view
    layer = view.object_layer
    obj = _shape()
    layer.add_object(obj)
    layer.select_object(obj)
    view.grid.copy()
    layer.select_object(None)
    view.model.set_cell_value(0, 0, 5)
    view.selection.select_cell(0, 0)
    view.grid.copy()  # cells now own the clipboard
    view.selection.select_cell(5, 5)
    view.grid.paste()
    assert view.model.get_cell_value(5, 5) == 5
    assert len(view.model.drawings) == 1


def test_format_object_resizes_two_cell_objects_and_keeps_position(qapp: object) -> None:
    wb = WorkbookModel()
    geo = wb.sheets[0].geometry
    obj = _shape()
    x, y, _w, _h = object_sheet_rect(obj, geo)
    dlg = FormatObjectDialog(obj, geometry=geo)
    dlg.spin_width.setValue(200)
    dlg.spin_height.setValue(90)
    dlg.spin_rotation.setValue(30)
    dlg.radio_absolute.setChecked(True)
    dlg._apply_and_accept()
    assert object_sheet_rect(obj, geo) == (x, y, 200, 90)  # absolute now, same place
    assert obj.rotation == 30
    obj.anchor_type = AnchorType.TWO_CELL
    assert object_sheet_rect(obj, geo) == (x, y, 200, 90)  # anchors kept in step
    dlg.deleteLater()


def test_dragging_absolute_object_moves_by_the_mouse_delta(win: LedgerWindow) -> None:
    view = win.spreadsheet_view
    layer = view.object_layer
    obj = _shape(anchor_type=AnchorType.ABSOLUTE, abs_rect=(100, 80, 60, 40))
    layer.add_object(obj)
    layer.select_object(obj)
    start = layer.get_object_rect(obj).center()
    layer.mousePressEvent(
        _mouse(QMouseEvent.Type.MouseButtonPress, start, Qt.MouseButton.LeftButton)
    )
    for step in (10, 20, 30):
        layer.mouseMoveEvent(
            _mouse(
                QMouseEvent.Type.MouseMove, start + QPoint(step, step), Qt.MouseButton.LeftButton
            )
        )
    layer.mouseReleaseEvent(
        _mouse(QMouseEvent.Type.MouseButtonRelease, start + QPoint(30, 30), Qt.MouseButton.NoButton)
    )
    assert obj.abs_rect == (130, 110, 60, 40)


def test_double_click_edits_text_inline_with_undo(win: LedgerWindow) -> None:
    view = win.spreadsheet_view
    layer = view.object_layer
    obj = _shape(kind="textbox", text="old")
    layer.add_object(obj)
    pos = layer.get_object_rect(obj).center()
    layer.mouseDoubleClickEvent(
        _mouse(QMouseEvent.Type.MouseButtonDblClick, pos, Qt.MouseButton.LeftButton)
    )
    assert layer.is_editing_text
    layer._text_editor.setPlainText("new text")
    layer.finish_text_editing(commit=True)
    assert obj.text == "new text"
    view.grid.undo()
    assert view.model.drawings[0].text == "old"


def test_shape_gallery_inserts_presets(win: LedgerWindow) -> None:
    menu = win.shape_gallery_menu()
    categories = [a.menu() for a in menu.actions() if a.menu() is not None]
    assert len(categories) == len(SHAPE_GALLERY)
    star = next(a for m in categories for a in m.actions() if a.text() == "五角星")
    star.trigger()
    _click_to_draw(win)  # the gallery arms drag-to-draw (issue 607)
    assert win.spreadsheet_view.model.drawings[-1].geometry == "star5"


def test_object_details_survive_xlsx(qapp: object) -> None:
    wb = WorkbookModel()
    sheet = wb.sheets[0]
    obj = _shape(kind="shape", geometry="rightArrow", fill_alpha=0.5, flip_h=True, rotation=45.0)
    custom = _shape(
        id=2,
        kind="shape",
        geometry="custom",
        custom_path={
            "paths": [
                {
                    "w": 100,
                    "h": 100,
                    "cmds": [["M", 0, 0], ["L", 100, 0], ["L", 50, 100], ["Z"]],
                    "fill": "norm",
                }
            ]
        },
        line_visible=False,
        fill_type="none",
    )
    sheet.drawings = [obj, custom]
    back = read_xlsx(write_xlsx(wb)).sheets[0].drawings
    a, b = back[0], back[1]
    assert a.flip_h and round(a.rotation) == 45 and abs(a.fill_alpha - 0.5) < 0.01
    assert b.geometry == "custom" and b.custom_path["paths"][0]["cmds"][1] == ["L", 100.0, 0.0]
    assert not b.line_visible and b.fill_type == "none"


def _click_to_draw(win) -> None:
    """Finish a drag-to-draw insertion with a click (default size)."""
    from PySide6.QtCore import QPoint

    layer = win.spreadsheet_view.object_layer
    layer.begin_insert_drag(QPoint(120, 120))
    layer.finish_insert_drag(QPoint(120, 120))
