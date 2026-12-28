# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Text stays where the grid paints it when its cell is edited (#1182)."""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest

from atboffice.modules.spreadsheet.models.conditional_format import CFRule, ConditionalFormat
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.modules.spreadsheet.view import SpreadsheetView

ROW, COL = 3, 1


@pytest.fixture
def view(qtbot):
    wb = WorkbookModel()
    sheet = wb.sheets[0]
    sheet.set_cell_value(ROW, COL, "HHH")
    sheet.geometry.set_row_height(ROW, 38)
    widget = SpreadsheetView(workbook=wb)
    qtbot.addWidget(widget)
    widget.resize(900, 700)
    widget.show()
    QTest.qWait(10)
    return widget


def _ink_rows(image: QImage) -> tuple[int, int]:
    """First and last row with dark pixels, away from the borders and the caret."""
    # "HHH" is some 25 pixels wide; the caret comes after it.
    ratio = image.devicePixelRatio()
    columns = range(round(4 * ratio), round(14 * ratio))
    rows = [
        y
        for y in range(3, image.height() - 3)
        if any(QColor(image.pixel(x, y)).lightness() < 110 for x in columns)
    ]
    return rows[0], rows[-1]


def _edit_shift(view, zoom: float) -> tuple[int, int]:
    """How far the first and last row of ink move when the cell is edited."""
    grid, ctl = view.grid, view.editor_controller
    grid.set_zoom(zoom)
    grid.reveal(ROW, COL)
    view.selection.select_cell(ROW, COL)
    rect = grid.device_cell_rect(ROW, COL)
    idle = _ink_rows(grid.viewport().grab(rect).toImage())
    ctl.begin_edit(ROW, COL)
    active = _ink_rows(grid.viewport().grab(rect).toImage())
    ctl.cancel()
    return active[0] - idle[0], active[1] - idle[1]


@pytest.mark.parametrize("zoom", [0.75, 1.0, 1.5, 2.0])
@pytest.mark.parametrize("align", ["bottom", "center", "top", None])
def test_text_does_not_jump(view, align, zoom):
    cell = view.model.get_cell(ROW, COL)
    if align is not None:
        cell.align_v = align
    first, last = _edit_shift(view, zoom)
    if zoom == 1.0 and align != "top":
        assert (first, last) == (0, 0)
        return
    # Zoomed glyphs are hinted differently, and text at the very top gives way to the
    # border of the editor; the line they stand on is the same within a pixel.
    assert abs(first) <= 2
    assert abs(last) <= (1 if zoom >= 1 else 2)


def test_first_line_of_wrapped_text_stays(view):
    cell = view.model.get_cell(ROW, COL)
    cell.value = "HHH and more words"
    cell.wrap_text = True
    ctl = view.editor_controller
    ctl.begin_edit(ROW, COL)
    wrapped = ctl.in_cell_editor.viewport().y()
    ctl.cancel()
    cell.wrap_text = False
    ctl.begin_edit(ROW, COL)
    assert wrapped < ctl.in_cell_editor.viewport().y()


@pytest.mark.parametrize("align", ["bottom", "center", "top"])
def test_new_lines_stay_visible(view, align):
    view.model.get_cell(ROW, COL).align_v = align
    ctl = view.editor_controller
    ctl.begin_edit(ROW, COL)
    editor = ctl.in_cell_editor
    tops = [editor.viewport().y()]
    for _ in range(4):
        QTest.keyClick(editor, Qt.Key.Key_Return, Qt.KeyboardModifier.AltModifier)
        QTest.keyClicks(editor, "x")
        tops.append(editor.viewport().y())
        assert editor.verticalScrollBar().value() == 0
        assert editor.cursorRect().bottom() <= editor.viewport().height()
    assert tops == sorted(tops, reverse=True)  # lines above move up, never down
    assert editor.text() == "HHH" + "\nx" * 4


def test_cell_colours_show_while_editing(view):
    cell = view.model.get_cell(ROW, COL)
    cell.bg_color, cell.fg_color = "#ffcc00", "#aa0000"
    ctl = view.editor_controller
    ctl.begin_edit(ROW, COL)
    image = ctl.in_cell_editor.grab().toImage()
    assert QColor(image.pixel(image.width() - 6, 6)).name() == "#ffcc00"
    ctl.cancel()

    # The next cell has no colours of its own.
    ctl.begin_edit(ROW + 1, COL)
    image = ctl.in_cell_editor.grab().toImage()
    assert QColor(image.pixel(image.width() - 6, 6)).name() != "#ffcc00"


def test_white_text_on_the_fill_of_a_rule_stays_readable(view):
    cell = view.model.get_cell(ROW, COL)
    cell.fg_color = "#FFFFFF"

    def colors() -> set[str]:
        view.editor_controller.begin_edit(ROW, COL)
        image = view.editor_controller.in_cell_editor.viewport().grab().toImage()
        view.editor_controller.cancel()
        return {
            QColor(image.pixel(x, y)).name()
            for x in range(image.width())
            for y in range(image.height())
        }

    assert len(colors()) > 1
    rule = CFRule(type="expression", formula=["TRUE"], bg_color="#1F4E78")
    box = (ROW, COL, ROW, COL)
    view.model.add_conditional_format(ConditionalFormat("B4", [box], [rule]))
    assert {"#1f4e78", "#ffffff"} <= colors()


def test_assist_and_f4_work_in_a_tall_row(view):
    ctl = view.editor_controller
    ctl.begin_edit(ROW, COL, initial_text="")
    editor = ctl.in_cell_editor
    QTest.keyClicks(editor, "=SU")
    assert editor.completion_list.isVisible()
    assert editor.completion_list.y() == editor.y() + editor.height()
    editor.setText("=A1")
    QTest.keyClick(editor, Qt.Key.Key_F4)
    assert editor.text() == "=$A$1"
