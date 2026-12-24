# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Tables, Drawing and Picture toolbar choices are honoured (#581, Q36/Q37/Q38)."""

from __future__ import annotations

from PySide6.QtCore import QPointF

from atboffice.drawing.shape_style import DmlLine
from atboffice.modules.writer.models.document import Document, Paragraph, TextItem
from atboffice.modules.writer.models.drawing import ShapeItem
from atboffice.modules.writer.models.table import create_simple_table
from atboffice.modules.writer.views import canvas_table_tool
from atboffice.modules.writer.views.caret_controller import DocPos, Selection
from atboffice.ui.shell.quire_window import QuireWindow


def _table_window(qtbot) -> tuple[QuireWindow, object]:
    doc = Document()
    tbl = create_simple_table(2, 2, width=400.0)
    doc.main.blocks = [Paragraph(runs=[TextItem("x")]), tbl, Paragraph()]
    win = QuireWindow()
    qtbot.addWidget(win)
    canvas = win.writer_view.canvas_view
    canvas.set_document(doc)
    first = tbl.rows[0].cells[0].blocks[0]
    canvas.controller.pos = DocPos(first.id, 0)
    canvas.controller.selection = Selection(canvas.controller.pos, canvas.controller.pos)
    return win, tbl


def test_border_button_uses_line_style_and_weight(qtbot) -> None:
    win, tbl = _table_window(qtbot)
    reg = win.action_registry
    reg.trigger_action("tbl_line_double")
    reg.trigger_action("tbl_weight_225")
    reg.trigger_action("tbl_border_all")
    top = tbl.tbl_pr.borders["top"]
    assert top.val == "double" and top.sz == 2.25
    # The pen also goes to the Draw Table tool.
    pen = win.writer_view.canvas_view.table_pen
    assert pen.val == "double" and pen.sz == 2.25
    win.set_modified(False)


def test_border_split_lists_presets_and_repeats_last(qtbot) -> None:
    win, tbl = _table_window(qtbot)
    reg = win.action_registry
    for preset in ("outside", "inside", "top", "bottom", "left", "right", "none"):
        assert reg.has_action(f"tbl_border_{preset}"), preset
    reg.trigger_action("tbl_border_none")
    reg.trigger_action("tbl_border_top")
    tbl.tbl_pr.borders = {}
    reg.trigger_action("tableBorderBtn")  # repeats "top"
    assert set(tbl.tbl_pr.borders) == {"top"}
    win.set_modified(False)


def test_shading_offers_a_palette(qtbot) -> None:
    win, tbl = _table_window(qtbot)
    reg = win.action_registry
    shade_ids = [a for a in reg._specs if a.startswith("tbl_shade_")]
    assert len(shade_ids) >= 10
    reg.trigger_action("tbl_shade_green")
    assert tbl.rows[0].cells[0].tc_pr.shd.fill == "CCFFCC"
    win.set_modified(False)


def test_draw_table_splits_at_drawn_position_with_pen(qtbot) -> None:
    win, tbl = _table_window(qtbot)
    canvas = win.writer_view.canvas_view
    win.action_registry.trigger_action("tbl_line_dot")
    cell = tbl.rows[0].cells[0]
    from PySide6.QtCore import QRectF

    rect = QRectF(0, 0, 200, 100)
    canvas.set_table_tool("draw")
    canvas._table_draw_start = QPointF(10, 25)
    canvas._table_draw_start_cell = {
        "table": tbl,
        "cell": cell,
        "row_idx": 0,
        "cell_idx": 0,
        "col_idx": 0,
        "span": 1,
        "rect_vp": rect,
    }

    class _Ev:
        def button(self):
            from PySide6.QtCore import Qt

            return Qt.MouseButton.LeftButton

    canvas._event_pos = lambda _e: QPointF(190, 25)
    assert canvas_table_tool.handle_table_tool_release(canvas, _Ev())
    assert len(tbl.rows) == 3
    top_h, bottom_h = tbl.rows[0].tr_pr.h, tbl.rows[1].tr_pr.h
    assert top_h < bottom_h  # drawn a quarter of the way down, not in half
    assert tbl.rows[0].cells[0].tc_pr.borders["bottom"].val == "dotted"
    win.set_modified(False)


def _shape_window(qtbot) -> tuple[QuireWindow, ShapeItem]:
    from atboffice.modules.writer.models.drawing import FloatProperties

    win = QuireWindow()
    qtbot.addWidget(win)
    canvas = win.writer_view.canvas_view
    shape = ShapeItem(width=80.0, height=40.0)
    shape.float_pr = FloatProperties()
    canvas.doc.main.paras[0].runs.append(shape)
    canvas.refresh_layout()
    canvas.select_float(0, shape)
    win._sync_toolbar_states()
    return win, shape


def test_drawing_drops_list_all_styles_and_repeat_last(qtbot) -> None:
    win, shape = _shape_window(qtbot)
    reg = win.action_registry
    shape.geometry = "line"  # only a line has arrowheads
    for aid in ("draw_weight_025", "draw_weight_60", "draw_dash_lgdashdot", "draw_arrow_both"):
        assert reg.has_action(aid), aid
    reg.trigger_action("draw_weight_30")
    assert isinstance(shape.line, DmlLine) and shape.line.width == 3.0
    reg.trigger_action("draw_weight_05")
    shape.line.width = 0.75
    reg.trigger_action("draw_line_style")  # main button repeats 0.5 pt
    assert shape.line.width == 0.5

    reg.trigger_action("draw_arrow_both")
    assert shape.line.head and shape.line.tail
    reg.trigger_action("draw_arrow_none")
    assert shape.line.head is None and shape.line.tail is None
    win.set_modified(False)
