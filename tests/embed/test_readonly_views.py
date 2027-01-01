# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Read-only views let people look, select and copy, and change nothing (#1348)."""

from __future__ import annotations

import copy
from typing import Any

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QInputMethodEvent, QKeyEvent, QMouseEvent
from PySide6.QtWidgets import QApplication, QGraphicsItem, QInputDialog, QMenu, QMessageBox, QWidget

from atboffice.modules.presentation.chart.model import ChartData
from atboffice.modules.presentation.models.comment import Comment
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.models.text import TextBody
from atboffice.modules.presentation.tools import table_ops
from atboffice.modules.presentation.views.slide_canvas import SlideCanvasView, SlideScene
from atboffice.modules.spreadsheet.models import structure
from atboffice.modules.spreadsheet.models.filter_model import AutoFilter
from atboffice.modules.spreadsheet.models.floating_object import CellAnchorPoint, FloatingObject
from atboffice.modules.spreadsheet.models.sheet_model import SheetDataModel
from atboffice.modules.spreadsheet.models.validation import DataValidation
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.modules.spreadsheet.view import SpreadsheetView
from atboffice.modules.spreadsheet.views import (
    grid_data_commands,
    grid_menus,
    object_menu,
    sheet_tab_bar,
)
from atboffice.modules.writer.models.document import Document, Paragraph, TextItem
from atboffice.modules.writer.models.snapshot import snapshot_document
from atboffice.modules.writer.models.table import create_simple_table
from atboffice.modules.writer.view import WriterView

K = Qt.Key
NONE = Qt.KeyboardModifier.NoModifier
CTRL = Qt.KeyboardModifier.ControlModifier
SHIFT = Qt.KeyboardModifier.ShiftModifier
ALT = Qt.KeyboardModifier.AltModifier

#: Every key an editor may react to, alone and with the usual modifiers.
KEYS = [
    *((key, "") for key in (K.Key_Backspace, K.Key_Delete, K.Key_Tab, K.Key_Backtab)),
    *((key, "") for key in (K.Key_Insert, K.Key_Escape, K.Key_Left, K.Key_Down)),
    *((key, "\r") for key in (K.Key_Return, K.Key_Enter)),
    *((K(K.Key_F1 + n), "") for n in range(1, 12)),
    *((K(K.Key_A + n), chr(97 + n)) for n in range(26)),
    *((K(K.Key_0 + n), chr(48 + n)) for n in range(10)),
    *((key, text) for key, text in ((K.Key_Space, " "), (K.Key_Equal, "="), (K.Key_Plus, "+"))),
    *((key, text) for key, text in ((K.Key_Minus, "-"), (K.Key_Semicolon, ";"))),
]


def press_every_key(widget: QWidget) -> None:
    for mods in (NONE, CTRL, SHIFT, ALT, CTRL | SHIFT, ALT | SHIFT):
        for key, text in KEYS:
            typed = text if mods in (NONE, SHIFT) else ""
            for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
                QApplication.sendEvent(widget, QKeyEvent(kind, key, mods, typed))


def mouse(widget: QWidget, kind: QEvent.Type, at: QPoint, *, held: bool = True) -> None:
    left = Qt.MouseButton.LeftButton
    pos = QPointF(at)
    buttons = left if held else Qt.MouseButton.NoButton
    button = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseMove else left
    event = QMouseEvent(kind, pos, QPointF(widget.mapToGlobal(at)), button, buttons, NONE)
    QApplication.sendEvent(widget, event)


def drag(widget: QWidget, start: QPoint, end: QPoint) -> None:
    mouse(widget, QEvent.Type.MouseButtonPress, start)
    for step in (1, 2, 3):
        mouse(widget, QEvent.Type.MouseMove, start + (end - start) * step / 3)
    mouse(widget, QEvent.Type.MouseButtonRelease, end, held=False)


def compose(widget: QWidget, text: str) -> None:
    event = QInputMethodEvent("ni", [])
    QApplication.sendEvent(widget, event)
    event = QInputMethodEvent()
    event.setCommitString(text)
    QApplication.sendEvent(widget, event)


# -- Writer ---------------------------------------------------------------------


@pytest.fixture
def writer(qtbot, monkeypatch) -> WriterView:
    doc = Document()
    doc.main.blocks.clear()
    linked = TextItem(text="linked ")
    linked.r_pr.link = {"url": "https://example.com/"}
    doc.main.blocks.append(Paragraph(runs=[linked, TextItem(text="mispeled words here")]))
    doc.main.blocks.append(create_simple_table(2, 2))
    for n in range(120):
        doc.main.blocks.append(Paragraph(runs=[TextItem(text=f"Line {n} of the text")]))
    view = WriterView(doc)
    qtbot.addWidget(view)
    view.resize(900, 600)
    view.show()
    view.canvas_view.setFocus()
    hints: list[str] = []
    monkeypatch.setattr(view.canvas_view, "_show_refusal", hints.append)
    view.hints = hints
    return view


def _text_point(view: WriterView, offset: int) -> QPoint:
    """Viewport point of character ``offset`` of the first paragraph."""
    from atboffice.modules.writer.models.position import DocPos

    canvas = view.canvas_view
    page, start, end = canvas.caret_line(DocPos(canvas.doc.main.blocks[0].id, offset))
    rect = canvas.page_rect_canvas(page)
    return QPoint(
        int(rect.left() + canvas.pt_to_px(start.x()) - canvas.horizontalScrollBar().value()) + 1,
        int(
            rect.top()
            + canvas.pt_to_px((start.y() + end.y()) / 2)
            - canvas.verticalScrollBar().value()
        ),
    )


def test_writer_refuses_every_edit_silently(writer) -> None:
    canvas = writer.canvas_view
    modified: list[int] = []
    canvas.controller.document_modified.connect(lambda: modified.append(1))
    QGuiApplication.clipboard().setText("pasted")
    writer.set_read_only(True)
    assert writer.is_read_only() and canvas.is_read_only()
    before = snapshot_document(canvas.doc)

    press_every_key(canvas)
    canvas.controller.select_all()
    press_every_key(canvas)
    compose(canvas, "你好")
    canvas.cut()
    canvas.paste()
    canvas.paste_plain_text("x")
    canvas.paste_html("<b>x</b>")
    canvas.toggle_list_style("bullet")
    canvas.insert_table(2, 2)
    canvas.insert_comment(text="x")
    canvas.update_fields()
    canvas.controller.insert_text("x")
    writer._on_new_comment()
    writer._on_page_setup_requested()
    writer.outline_widget._edit(lambda: pytest.fail("edited"))
    assert canvas.run_undoable(lambda: pytest.fail("edited"), checked=True) is False

    assert snapshot_document(canvas.doc) == before
    assert modified == [] and writer.hints == []
    assert not canvas.can_undo() and not canvas.undo()


def test_writer_dragging_text_or_rulers_changes_nothing(writer) -> None:
    canvas = writer.canvas_view
    writer.set_read_only(True)
    before = snapshot_document(canvas.doc)
    vp = canvas.viewport()
    a, b = _text_point(writer, 2), _text_point(writer, 15)
    drag(vp, a, b)
    selected = canvas.controller.get_selected_text()
    assert selected and selected in "linked mispeled words here"
    drag(vp, _text_point(writer, 6), _text_point(writer, 24))  # would move the selection
    for y in range(0, vp.height(), 40):
        for x in range(0, vp.width(), 60):
            mouse(vp, QEvent.Type.MouseButtonDblClick, QPoint(x, y))
            drag(vp, QPoint(x, y), QPoint(x + 30, y + 20))
    for ruler in (writer.h_ruler, writer.v_ruler):
        across = ruler is writer.h_ruler
        for at in range(0, ruler.width() if across else ruler.height(), 3):
            start = QPoint(at, 12) if across else QPoint(12, at)
            drag(ruler, start, start + (QPoint(40, 0) if across else QPoint(0, 40)))
            mouse(ruler, QEvent.Type.MouseButtonDblClick, start)
    assert snapshot_document(canvas.doc) == before
    assert canvas.hf_edit_kind is None and canvas.selected_float() is None
    assert writer.hints == []


def test_writer_still_selects_copies_scrolls_zooms_and_follows_links(writer, monkeypatch) -> None:
    canvas = writer.canvas_view
    writer.set_read_only(True)
    vp = canvas.viewport()
    mouse(vp, QEvent.Type.MouseMove, _text_point(writer, 3), held=False)
    assert vp.cursor().shape() == Qt.CursorShape.PointingHandCursor
    opened: list[Any] = []
    monkeypatch.setattr(canvas, "open_external_link", lambda link: opened.append(link) or True)
    at = QPointF(_text_point(writer, 3))
    left = Qt.MouseButton.LeftButton
    QApplication.sendEvent(
        vp, QMouseEvent(QEvent.Type.MouseButtonPress, at, vp.mapToGlobal(at), left, left, CTRL)
    )
    assert [link["url"] for link in opened] == ["https://example.com/"]

    mouse(vp, QEvent.Type.MouseButtonDblClick, _text_point(writer, 10))
    QGuiApplication.clipboard().clear()
    QApplication.sendEvent(canvas, QKeyEvent(QEvent.Type.KeyPress, K.Key_C, CTRL))
    assert QGuiApplication.clipboard().text().strip() == "mispeled"

    bar = canvas.verticalScrollBar()
    bar.setValue(0)
    for key in (K.Key_Down, K.Key_PageDown, K.Key_End):
        old = bar.value()
        QApplication.sendEvent(canvas, QKeyEvent(QEvent.Type.KeyPress, key, NONE))
        assert bar.value() > old
    zoom = canvas.zoom
    canvas.zoom_in()
    assert canvas.zoom > zoom


def test_writer_shows_no_caret_squiggles_or_edit_commands(writer, monkeypatch) -> None:
    canvas = writer.canvas_view
    painted: list[str] = []
    monkeypatch.setattr(canvas, "_paint_caret", lambda *_: painted.append("caret"))
    monkeypatch.setattr(canvas, "_draw_spellcheck_for_text", lambda *_, **__: painted.append("s"))
    writer.set_read_only(True)
    canvas.setFocus()
    canvas.controller.reset_blink()
    canvas._ensure_caret_active()
    canvas.grab()
    assert painted == []
    assert not canvas.controller._blink_timer.isActive()
    assert canvas.inputMethodQuery(Qt.InputMethodQuery.ImEnabled) is False
    page, pt = canvas.viewport_to_doc_coords(_text_point(writer, 10))
    labels = [a.text() for a in canvas.build_context_menu(page, pt).actions() if a.text()]
    assert labels == ["复制(&C)", "全选(&A)"]


def test_writer_edits_again_after_read_only(writer) -> None:
    canvas = writer.canvas_view
    writer.set_read_only(True)
    writer.set_read_only(False)
    assert not writer.is_read_only()
    assert canvas.inputMethodQuery(Qt.InputMethodQuery.ImEnabled) is True
    assert writer.tab_selector.isEnabled() and writer.review_toolbar.isEnabled()
    QApplication.sendEvent(canvas, QKeyEvent(QEvent.Type.KeyPress, K.Key_Z, NONE, "z"))
    compose(canvas, "好")
    assert canvas.doc.main.blocks[0].runs[0].text.startswith("z好")
    assert canvas.controller._blink_timer.isActive()
    assert canvas.can_undo() and canvas.undo()


def test_writer_split_pane_is_read_only_too(writer) -> None:
    writer.set_read_only(True)
    writer.set_split(True)
    assert writer.split_canvas.is_read_only()
    writer.set_read_only(False)
    assert not writer.split_canvas.is_read_only()
    writer.set_split(False)


# -- Spreadsheet ----------------------------------------------------------------


@pytest.fixture
def ledger(qtbot, monkeypatch) -> SpreadsheetView:
    first, second = SheetDataModel(name="Data"), SheetDataModel(name="More")
    for r in range(60):
        for c in range(4):
            first.set_cell_value(r, c, r * 10 + c)
    first.set_cell_value(0, 0, "Head")
    first.auto_filter = AutoFilter(0, 0, 59, 3)
    first.add_data_validation(
        DataValidation(type="list", formula1="a,b", ranges=[(3, 1, 3, 1)], sqref="B4")
    )
    first.drawings.append(
        FloatingObject(
            id=1,
            kind="rect",
            name="Box",
            from_point=CellAnchorPoint(col=5, row=3),
            to_point=CellAnchorPoint(col=8, row=9),
        )
    )
    view = SpreadsheetView(WorkbookModel(sheets=[first, second]))
    qtbot.addWidget(view)
    view.resize(1000, 600)
    view.show()
    view.grid.setFocus()
    for box in ("information", "warning", "question"):
        monkeypatch.setattr(QMessageBox, box, lambda *a: pytest.fail(f"message: {a[2]}"))

    class Menu(QMenu):
        def exec(self, *_args: object) -> None:
            view.menus.append(self)

    for module in (grid_menus, grid_data_commands, object_menu, sheet_tab_bar):
        monkeypatch.setattr(module, "QMenu", Menu)
    monkeypatch.setattr(QInputDialog, "getText", lambda *_a, **_k: pytest.fail("asked"))
    view.menus = []
    for index in (1, 0):  # showing a sheet for the first time sets up its outline
        view.workbook.set_active_sheet_index(index)
        view.grab()
    return view


def _workbook_state(view: SpreadsheetView) -> str:
    """Everything of the workbook but where its sheets are scrolled to and selected."""
    wb = view.workbook
    snap = structure.capture(wb, list(wb.sheets))
    for _sheet, state in snap["sheets"]:
        state.pop("view_state", None)
    return repr(snap) + repr([s.extra for s in wb.sheets])


def _sweep(widget: QWidget, step: int) -> None:
    for y in range(2, widget.height(), step):
        for x in range(2, widget.width(), step):
            drag(widget, QPoint(x, y), QPoint(x + 45, y + 35))
            mouse(widget, QEvent.Type.MouseButtonDblClick, QPoint(x, y))
            mouse(widget, QEvent.Type.MouseButtonRelease, QPoint(x, y), held=False)


def test_ledger_refuses_every_edit_silently(ledger) -> None:
    grid, tabs = ledger.grid, ledger.sheet_tab_bar
    QGuiApplication.clipboard().setText("7\t8")
    ledger.set_read_only(True)
    ledger.grab()
    before = _workbook_state(ledger)
    grid.selection.select_cell(3, 1)

    for cell in ((0, 0), (3, 1), (5, 2)):
        grid.selection.select_cell(*cell)
        press_every_key(grid)
        compose(grid, "你好")
    grid.cut()
    grid.paste()
    grid.clear_contents()
    grid.paste_special({"what": "values"})
    for command in (
        grid.fill_down, grid.fill_right, grid.fill_down_to_data, grid.create_list,
        grid.insert_selected_rows, grid.delete_selected_rows, grid.insert_selected_cols,
        grid.delete_selected_cols, grid.hide_selected_rows, grid.hide_selected_cols,
        grid.unhide_selected_rows, grid.unhide_selected_cols, grid.autofit_selected_cols,
        grid.autofit_selected_rows, grid.toggle_auto_filter, grid.toggle_total_row,
        grid.pick_list, grid._open_dv_dropdown, grid.undo, grid.redo, grid.open_sort_dialog,
        grid.open_format_cells_dialog, tabs.insert_sheet,
    ):  # fmt: skip
        assert not command()
    grid.insert_comment(0, 0)
    grid._open_filter_dropdown(0)
    assert not grid.sort_range(0, 0, 9, 3, [(0, True)])
    ledger.editor_controller.insert_text("x")
    ledger.editor_controller._on_fx_clicked()
    assert not ledger.go_to_name("NewName")

    assert not ledger.editor_controller.is_active
    assert _workbook_state(ledger) == before
    assert not ledger.workbook.dirty and not grid.history.can_undo()


def test_ledger_mouse_changes_nothing(ledger) -> None:
    grid = ledger.grid
    ledger.set_read_only(True)
    ledger.grab()
    before = _workbook_state(ledger)
    grid.selection.select_cell(2, 2)
    grid.selection.extend_to(5, 3)
    rect = grid.cell_rect(5, 3)
    drag(grid.viewport(), rect.bottomRight(), rect.bottomRight() + QPoint(0, 120))  # fill handle
    edge = grid.cell_rect(2, 2).topLeft()
    drag(grid.viewport(), edge, edge + QPoint(150, 150))  # selection border
    _sweep(grid.viewport(), 37)
    _sweep(ledger.object_layer, 61)
    _sweep(ledger.sheet_tab_bar._strip, 13)
    assert not ledger.editor_controller.is_active
    assert not ledger.object_layer.is_editing_text and not ledger.sheet_tab_bar._is_renaming
    ledger.workbook.set_active_sheet_index(0)
    assert _workbook_state(ledger) == before


def test_ledger_tabs_and_objects_are_fixed(ledger) -> None:
    tabs, layer = ledger.sheet_tab_bar, ledger.object_layer
    ledger.set_read_only(True)
    before = _workbook_state(ledger)
    assert tabs.insert_sheet() is None
    assert not tabs.delete_sheet(1) and tabs.duplicate_sheet(0) is None
    assert not tabs.finish_tab_drag(0, 2) and not tabs.finish_tab_drag(0, 2, copy=True)
    assert not tabs.hide_sheet(1) and not tabs.open_move_copy_dialog(0)
    tabs.set_tab_color(0, QColor("red"))
    tabs.start_rename(0)
    assert not tabs.commit_rename("Renamed")
    tabs._show_tab_context_menu(0, QPoint(0, 0))
    assert ledger.menus == []

    layer.select_object(layer.objects[0])
    layer.copy_selected()
    press_every_key(layer)
    layer.select_object(layer.objects[0])
    assert not layer.delete_selected() and not layer.cut_selected()
    assert layer.paste() is None and not layer.nudge_selected(5, 5)
    assert not layer.start_text_editing(layer.objects[0])
    layer.open_format_dialog(layer.objects[0])
    assert _workbook_state(ledger) == before


def test_ledger_still_selects_copies_scrolls_zooms_and_switches_sheets(ledger) -> None:
    grid = ledger.grid
    ledger.set_read_only(True)
    a, b = grid.cell_rect(1, 1).center(), grid.cell_rect(2, 2).center()
    drag(grid.viewport(), a, b)
    rg = grid.selection.primary_range
    assert (rg.min_r, rg.min_c, rg.max_r, rg.max_c) == (1, 1, 2, 2)
    QApplication.sendEvent(grid, QKeyEvent(QEvent.Type.KeyPress, K.Key_C, CTRL))
    assert QGuiApplication.clipboard().text().split() == ["11", "12", "21", "22"]
    assert ledger.formula_bar.text() == "22"
    assert ledger.formula_bar.formula_input.isReadOnly()
    QApplication.sendEvent(grid, QKeyEvent(QEvent.Type.KeyPress, K.Key_PageDown, NONE))
    assert grid.verticalScrollBar().value() > 0
    QApplication.sendEvent(grid, QKeyEvent(QEvent.Type.KeyPress, K.Key_PageDown, CTRL))
    assert ledger.workbook.active_sheet_index == 1
    ledger.sheet_tab_bar.click_tab(0, NONE)
    assert ledger.workbook.active_sheet_index == 0
    zoom = grid.zoom
    ledger.zoom_in()
    assert grid.zoom > zoom
    grid.open_context_menu()
    assert [a.text() for a in ledger.menus[-1].actions()] == ["复制(&C)"]


def test_ledger_edits_again_after_read_only(ledger) -> None:
    grid = ledger.grid
    ledger.set_read_only(True)
    ledger.set_read_only(False)
    assert not ledger.is_read_only() and not ledger.formula_bar.formula_input.isReadOnly()
    assert ledger.formula_bar.btn_fx.isEnabled()
    grid.selection.select_cell(4, 1)
    QApplication.sendEvent(grid, QKeyEvent(QEvent.Type.KeyPress, K.Key_5, NONE, "5"))
    assert ledger.editor_controller.is_active and ledger.editor_controller.commit()
    assert grid.model.get_cell(4, 1).value == 5
    assert grid.undo() and grid.model.get_cell(4, 1).value == 41
    assert ledger.sheet_tab_bar.insert_sheet() is not None


def test_ledger_split_pane_is_read_only_too(ledger) -> None:
    ledger.set_read_only(True)
    ledger.toggle_split()
    pane = ledger.split_grid
    parts = (pane, pane.editor_controller, pane.object_layer)
    assert all(part.is_read_only() for part in parts)
    ledger.set_read_only(False)
    assert not any(part.is_read_only() for part in parts)
    ledger.toggle_split()


# -- Presentation ---------------------------------------------------------------


@pytest.fixture
def lectern(qtbot) -> SlideCanvasView:
    pres = Presentation.create_new()
    slide = pres.slides[0]
    box = Shape(id="box", type="text", x=80, y=60, w=240, h=60, text=TextBody.from_text("Hello"))
    cells = [[{"text": "a"}, {"text": "b"}], [{"text": "c"}, {"text": "d"}]]
    table = Shape(
        id="tbl", type="table", x=400, y=300, w=240, h=80,
        tbl={"cols": [120.0, 120.0], "rows": [{"h": 40.0, "cells": row} for row in cells]},
    )  # fmt: skip
    chart = Shape(id="chart", type="chart", x=60, y=300, w=240, h=160)
    chart.chart = ChartData.create_sample("pie").to_dict()
    for shape in (box, table, chart):
        slide.add_shape(shape)
    slide.comments.append(Comment(id="c1", author_id="0", text="note", x=700, y=40))
    view = SlideCanvasView(SlideScene(slide, pres))
    qtbot.addWidget(view)
    view.resize(1000, 600)
    view.show()
    view.setFocus()
    view.edits = []
    view.scene().contentEdited.connect(lambda: view.edits.append("edit"))
    view.scene().nudged.connect(lambda: view.edits.append("nudge"))
    return view


def _slide_state(view: SlideCanvasView) -> str:
    """The slide as it is saved; drawing a table cell may turn its text into a TextBody."""
    slide = copy.deepcopy(view.scene().slide)
    for shape in slide.shapes:
        if shape.tbl:
            table_ops.normalize(shape.tbl)
            for row in shape.tbl["rows"]:
                for cell in row["cells"]:
                    table_ops.ensure_tx(cell)
    return repr(slide)


def _item_point(view: SlideCanvasView, shape_id: str, dx: float = 0.5, dy: float = 0.5) -> QPoint:
    item = view.scene().get_shape_item(shape_id)
    shape = item.model
    return view.mapFromScene(item.mapToScene(QPointF(shape.w * dx, shape.h * dy)))


def test_lectern_refuses_every_edit_silently(lectern) -> None:
    scene = lectern.scene()
    QGuiApplication.clipboard().setText("pasted")
    before = _slide_state(lectern)
    lectern.set_read_only(True)
    assert lectern.is_read_only() and scene.is_read_only()
    for shape_id in ("box", "tbl", "chart"):
        scene.clearSelection()
        scene.get_shape_item(shape_id).setSelected(True)
        press_every_key(lectern)
        compose(lectern, "你好")
    scene.select_all_shapes()
    lectern.cut()
    lectern.paste()
    assert not lectern.paste_formats() and not lectern.paste_as("text")
    assert lectern.insert_comment_at(5, 5) is None
    lectern._open_background_dialog()
    scene.delete_selected()
    scene.bring_to_front()
    scene.align_shapes("L")
    scene.distribute_shapes("h")
    assert scene.group_selected() is None and not scene.ungroup_selected()
    scene.set_drawing_tool({"type": "rect"})
    assert scene.current_tool is None
    box = scene.get_shape_item("box")
    assert not lectern._can_start_direct_text_edit(box)
    assert scene.get_shape_item("tbl").start_cell_editing(0, 0) is None
    assert _slide_state(lectern) == before
    assert lectern.edits == []


def test_lectern_mouse_changes_nothing(lectern) -> None:
    scene, vp = lectern.scene(), lectern.viewport()
    before = _slide_state(lectern)
    lectern.set_read_only(True)
    for shape_id in ("box", "tbl", "chart"):
        item = scene.get_shape_item(shape_id)
        assert not item.flags() & QGraphicsItem.GraphicsItemFlag.ItemIsMovable
        center = _item_point(lectern, shape_id)
        drag(vp, center, center + QPoint(60, 40))
        assert item.isSelected()
        assert not any(handle.isVisible() for handle in item._handles)
        for dx, dy in ((0, 0), (1, 1), (0.5, 0), (0.5, 1), (0.5, -0.3)):  # corners, rotation
            corner = _item_point(lectern, shape_id, dx, dy)
            drag(vp, corner, corner + QPoint(50, 30))
        mouse(vp, QEvent.Type.MouseButtonDblClick, center)
        mouse(vp, QEvent.Type.MouseButtonRelease, center, held=False)
    scene.finish_active_text_editing()
    assert _slide_state(lectern) == before
    assert lectern.edits == []


def test_lectern_text_can_be_selected_and_copied(lectern) -> None:
    scene, vp = lectern.scene(), lectern.viewport()
    before = _slide_state(lectern)
    lectern.set_read_only(True)
    mouse(vp, QEvent.Type.MouseButtonPress, _item_point(lectern, "box"))
    mouse(vp, QEvent.Type.MouseButtonRelease, _item_point(lectern, "box"), held=False)
    mouse(vp, QEvent.Type.MouseButtonDblClick, _item_point(lectern, "box"))
    mouse(vp, QEvent.Type.MouseButtonRelease, _item_point(lectern, "box"), held=False)
    editor = lectern._active_text_editor()
    assert editor is not None and editor.is_read_only()
    press_every_key(lectern)
    editor = editor if lectern._active_text_editor() else None
    if editor is None:  # Esc left the text
        editor = scene.get_shape_item("box").start_text_editing()
    editor.set_bold(True)
    editor.paste()
    cursor = editor.textCursor()
    cursor.setPosition(1)
    cursor.setPosition(3, cursor.MoveMode.KeepAnchor)
    editor.setTextCursor(cursor)
    QGuiApplication.clipboard().clear()
    lectern.copy()
    assert QGuiApplication.clipboard().text() == "el"
    scene.sync_active_text_editing()
    editor.commit_and_finish()
    assert not scene.has_active_text_editing()

    scene.clearSelection()
    at = _item_point(lectern, "tbl", 0.25, 0.25)
    mouse(vp, QEvent.Type.MouseButtonPress, at)
    mouse(vp, QEvent.Type.MouseButtonRelease, at, held=False)
    QApplication.sendEvent(lectern, QKeyEvent(QEvent.Type.KeyPress, K.Key_C, CTRL))
    assert QGuiApplication.clipboard().text() == "a"
    assert _slide_state(lectern) == before
    assert lectern.edits == []


def test_lectern_still_zooms_and_leaves_slide_keys_to_its_parent(lectern) -> None:
    lectern.set_read_only(True)
    lectern.set_zoom(1.0)
    lectern.zoom_in()
    assert lectern.zoom > 1.0
    for key in (K.Key_PageUp, K.Key_PageDown, K.Key_Up, K.Key_Down):
        event = QKeyEvent(QEvent.Type.KeyPress, key, NONE)
        lectern.keyPressEvent(event)
        assert not event.isAccepted()
    menu = lectern.build_context_menu(lectern.mapToScene(_item_point(lectern, "box")))
    assert [action.text() for action in menu.actions()] == ["复制"]


def test_lectern_comments_are_shown_but_not_changed(lectern) -> None:
    lectern.set_read_only(True)
    comment = lectern.scene().slide.comments[0]
    lectern.show_comment_card(comment)
    card = lectern._active_card
    assert card.text_edit.isReadOnly() and card.text_edit.toPlainText() == "note"
    assert card.del_btn.isHidden() and card.reply_input.isHidden() and card.status_btn.isHidden()
    lectern.scene().remove_comment(comment)
    assert lectern.scene().slide.comments == [comment] and lectern.edits == []


def test_lectern_edits_again_after_read_only(lectern) -> None:
    lectern.set_read_only(True)
    lectern.set_read_only(False)
    scene = lectern.scene()
    box = scene.get_shape_item("box")
    assert box.flags() & QGraphicsItem.GraphicsItemFlag.ItemIsMovable
    box.setSelected(True)
    assert any(handle.isVisible() for handle in box._handles)
    QApplication.sendEvent(lectern, QKeyEvent(QEvent.Type.KeyPress, K.Key_Right, NONE))
    assert box.model.x == 81 and lectern.edits == ["nudge"]
    assert box.start_text_editing().textInteractionFlags() & (Qt.TextInteractionFlag.TextEditable)
    scene.finish_active_text_editing(commit=False)
