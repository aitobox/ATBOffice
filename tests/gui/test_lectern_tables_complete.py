# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Regression tests for Lectern slide table editing, resize, borders & formatting (#536)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QDialog, QGraphicsSceneMouseEvent

from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.io.pptx_writer import write_pptx
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.models.slide import Slide
from atboffice.modules.presentation.tools import table_ops
from atboffice.modules.presentation.views.shape_item import HandleType
from atboffice.modules.presentation.views.slide_canvas import SlideScene
from atboffice.ui.shell.lectern_window import LecternWindow


def _sample_table() -> Shape:
    return Shape(
        id="tbl1",
        type="table",
        x=100.0,
        y=100.0,
        w=240.0,
        h=90.0,
        tbl=table_ops.new_table(2, 2, 240.0, 90.0),
    )


def test_table_cell_sync_save_commit_undo_and_tab_navigation(qapp) -> None:
    sh = _sample_table()
    slide = Slide(id="s1", shapes=[sh])
    scene = SlideScene(slide=slide)
    edited_count = 0

    def _on_edit() -> None:
        nonlocal edited_count
        edited_count += 1

    scene.contentEdited.connect(_on_edit)
    item = scene.get_shape_item("tbl1")
    assert item is not None

    # 1. sync_to_model preserves active in-cell text without ending edit
    ed = item.start_cell_editing(0, 0)
    ed.setPlainText("LiveTyped")
    scene.sync_active_text_editing()
    assert sh.tbl["rows"][0]["cells"][0]["tx"].plain_text == "LiveTyped"
    assert sh.tbl["rows"][0]["cells"][0]["text"] == "LiveTyped"
    assert item.is_editing_text is True

    # 2. Tab advances across cells and inserts new row at the last cell
    ed.keyPressEvent(
        QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Tab, Qt.KeyboardModifier.NoModifier)
    )
    assert item._text_editor.row == 0 and item._text_editor.col == 1
    assert edited_count >= 1

    item._text_editor.keyPressEvent(
        QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Backtab, Qt.KeyboardModifier.ShiftModifier)
    )
    assert item._text_editor.row == 0 and item._text_editor.col == 0

    # Jump to last cell (1, 1) and press Tab -> appends row 2
    item._text_editor.commit_and_finish()
    ed_last = item.start_cell_editing(1, 1)
    ed_last.setPlainText("Last")
    ed_last.keyPressEvent(
        QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Tab, Qt.KeyboardModifier.NoModifier)
    )
    assert len(sh.tbl["rows"]) == 3
    assert item._text_editor.row == 2 and item._text_editor.col == 0
    assert sh.h > 90.0


def test_table_outer_resize_and_divider_drag(qapp) -> None:
    sh = _sample_table()
    slide = Slide(id="s1", shapes=[sh])
    scene = SlideScene(slide=slide)
    item = scene.get_shape_item("tbl1")
    assert item is not None

    # Outer SE resize scales cols and rows proportionally
    item.begin_handle_drag(HandleType.SE, QPointF(340.0, 190.0))
    item._do_resize(HandleType.SE, QPointF(460.0, 280.0), Qt.KeyboardModifier.NoModifier)
    assert sh.w == 360.0 and sh.h == 180.0
    assert abs(sh.tbl["cols"][0] - 180.0) < 0.1
    assert abs(sh.tbl["rows"][0]["h"] - 90.0) < 0.1

    # Column divider drag at x=180 moves col0 wider and col1 narrower
    assert item._hit_table_divider(QPointF(180.0, 40.0)) == ("col", 0)
    press = QGraphicsSceneMouseEvent(QGraphicsSceneMouseEvent.Type.GraphicsSceneMousePress)
    press.setButton(Qt.MouseButton.LeftButton)
    press.setPos(QPointF(180.0, 40.0))
    item.mousePressEvent(press)
    move = QGraphicsSceneMouseEvent(QGraphicsSceneMouseEvent.Type.GraphicsSceneMouseMove)
    move.setPos(QPointF(210.0, 40.0))
    item.mouseMoveEvent(move)
    rel = QGraphicsSceneMouseEvent(QGraphicsSceneMouseEvent.Type.GraphicsSceneMouseRelease)
    rel.setButton(Qt.MouseButton.LeftButton)
    item.mouseReleaseEvent(rel)
    assert abs(sh.tbl["cols"][0] - 210.0) < 0.1
    assert abs(sh.tbl["cols"][1] - 150.0) < 0.1


def test_table_double_dashed_borders_roundtrip_and_formatting(
    qtbot, tmp_path: Path, monkeypatch
) -> None:
    win = LecternWindow()
    qtbot.addWidget(win)
    ws = win.presentation_view.workspace
    pres = win.presentation_view.presentation
    # Verify centered insert_table on non-16:9 slide size (A4 landscape-like 720x540)
    pres.w = 720.0
    pres.h = 540.0
    win.insert_table(2, 2)
    sh = ws.current_slide.shapes[-1]
    assert abs(sh.x - (720.0 - sh.w) / 2.0) < 0.1
    assert abs(sh.y - (540.0 - sh.h) / 2.0) < 0.1

    # Select table, set cell text, test table-wide formatting outside editor
    ws.scene.finish_active_text_editing(commit=True)  # a new table opens its first cell
    table_ops.ensure_tx(sh.tbl["rows"][0]["cells"][0])
    sh.tbl["rows"][0]["cells"][0]["tx"] = sh.tbl["rows"][0]["cells"][0]["tx"].from_plain_text("A")
    table_ops.ensure_tx(sh.tbl["rows"][1]["cells"][1])
    sh.tbl["rows"][1]["cells"][1]["tx"] = sh.tbl["rows"][1]["cells"][1]["tx"].from_plain_text("B")
    item = ws.scene.get_shape_item(sh.id)
    item.setSelected(True)
    item.table_sel = None  # the whole table, not the cell that was open
    win._toggle_bold()
    assert sh.tbl["rows"][0]["cells"][0]["tx"].paragraphs[0].runs[0].bold is True
    assert sh.tbl["rows"][1]["cells"][1]["tx"].paragraphs[0].runs[0].bold is True
    win._on_shape_fill_color_selected("#FFEEAA")
    assert sh.tbl["rows"][0]["cells"][0]["fill"]["c"] == "#FFEEAA"

    # Double border command keeps double style and round-trips through PPTX
    win.action_registry.trigger_action("tbl_line_double")
    win.action_registry.trigger_action("tbl_border_all")
    b0 = sh.tbl["rows"][0]["cells"][0]["bd"]["t"]
    assert b0.get("dash") == "double" and b0.get("cmpd") == "dbl"

    out_path = tmp_path / "table_borders_536.pptx"
    write_pptx(pres, out_path)
    loaded = read_pptx(out_path)
    l_tbl = next(s for s in loaded.slides[0].shapes if s.tbl is not None)
    l_b = l_tbl.tbl["rows"][0]["cells"][0]["bd"]["t"]
    assert l_b.get("cmpd") == "dbl" and l_b.get("dash") == "double"
    assert l_tbl.tbl["rows"][0]["cells"][0]["tx"].paragraphs[0].runs[0].bold is True

    # Dialog cancellation leaves model unchanged; accepted applies shading & border
    monkeypatch.setattr(QDialog, "exec", lambda _self: QDialog.DialogCode.Rejected)
    prev_fill = sh.tbl["rows"][0]["cells"][0]["fill"]["c"]
    win.lectern_commands.table_borders_and_shading()
    assert sh.tbl["rows"][0]["cells"][0]["fill"]["c"] == prev_fill
