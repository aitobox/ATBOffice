# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Regression tests for Lectern native Qt IME and P0 canvas/command fixes."""

from __future__ import annotations

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QGuiApplication, QInputMethodEvent, QKeyEvent
from PySide6.QtWidgets import QApplication

from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.models.text import TextBody
from atboffice.modules.presentation.views.shape_item import HandleType
from atboffice.ui.shell.lectern_window import LecternWindow


def test_lectern_ime_direct_typing_and_escape_commits(qtbot) -> None:
    win = LecternWindow()
    qtbot.addWidget(win)
    win.resize(1000, 700)
    win.show()
    QApplication.processEvents()

    canvas = win.presentation_view.canvas_view
    scene = win.presentation_view.scene
    assert canvas.testAttribute(Qt.WidgetAttribute.WA_InputMethodEnabled)
    assert canvas.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff
    assert canvas.verticalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff
    canvas.set_zoom(2.0, auto_fit=False)
    assert canvas.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAsNeeded
    assert canvas.verticalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAsNeeded
    canvas.zoom_fit()

    # Add a fresh text shape with empty text
    sh = Shape(
        id="t1", type="text", geom="rect", x=100, y=100, w=260, h=80, text=TextBody.from_text("")
    )
    scene.slide.add_shape(sh)
    scene.load_slide(scene.slide)
    item = scene.get_shape_item("t1")
    assert item is not None
    item.setSelected(True)
    canvas.setFocus()
    QApplication.processEvents()

    # 1. Direct IME on selected shape starts editing and commits Chinese
    commit_ev = QInputMethodEvent()
    commit_ev.setCommitString("幻灯片中文")
    canvas.inputMethodEvent(commit_ev)
    assert item.is_editing_text
    assert item._text_editor is not None
    assert canvas.hasFocus()

    # 2. Escape MUST commit typed text (not discard) and keep shape selected
    esc_ev = QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
    item._text_editor.keyPressEvent(esc_ev)
    assert not item.is_editing_text
    assert item.isSelected()
    assert "幻灯片中文" in sh.text.to_plain_text()

    # 3. Programmatic start_text_editing focuses canvas so WA_InputMethodEnabled is True
    win.clearFocus()
    item.start_text_editing()
    assert canvas.testAttribute(Qt.WidgetAttribute.WA_InputMethodEnabled)


def test_lectern_resize_no_runaway_and_center_aspect_lock(qtbot) -> None:
    win = LecternWindow()
    qtbot.addWidget(win)
    scene = win.presentation_view.scene
    sh = Shape(id="r1", type="shape", geom="rect", x=200.0, y=150.0, w=120.0, h=80.0)
    scene.slide.add_shape(sh)
    scene.load_slide(scene.slide)
    item = scene.get_shape_item("r1")
    assert item is not None
    item.setSelected(True)

    w_handle = next(h for h in item._handles if h.handle_type == HandleType.W)
    item.begin_handle_drag(w_handle, QPointF(200.0, 190.0))
    for step in range(1, 6):
        item.update_handle_drag(
            w_handle, QPointF(200.0 - step * 10.0, 190.0), Qt.KeyboardModifier.NoModifier
        )
    item.end_handle_drag(w_handle)

    assert sh.x == 150.0
    assert sh.w == 170.0
    assert sh.y == 150.0
    assert sh.h == 80.0

    # Shift+Alt center aspect-locked resize keeps center fixed at (150+170/2, 150+80/2) = (235, 190)
    nw_handle = next(h for h in item._handles if h.handle_type == HandleType.NW)
    item.begin_handle_drag(nw_handle, QPointF(150.0, 150.0))
    item.update_handle_drag(
        nw_handle,
        QPointF(133.0, 142.0),
        Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.AltModifier,
    )
    item.end_handle_drag(nw_handle)
    cx = sh.x + sh.w / 2.0
    cy = sh.y + sh.h / 2.0
    assert abs(cx - 235.0) < 0.2
    assert abs(cy - 190.0) < 0.2


def test_lectern_cut_copy_paste_align_bullets_crop_and_add_slide(qtbot) -> None:
    win = LecternWindow()
    qtbot.addWidget(win)
    win.show()
    scene = win.presentation_view.scene
    sh = Shape(
        id="t2",
        type="text",
        geom="rect",
        x=80,
        y=80,
        w=240,
        h=80,
        text=TextBody.from_text("CopyMe"),
    )
    pic = Shape(id="p1", type="image", geom="rect", x=400, y=80, w=120, h=90)
    scene.slide.add_shape(sh)
    scene.slide.add_shape(pic)
    scene.load_slide(scene.slide)

    # Copy/paste shape via BaseOfficeWindow hooks
    item = scene.get_shape_item("t2")
    item.setSelected(True)
    initial_count = len(scene.slide.shapes)
    win.copy()
    assert "CopyMe" in QGuiApplication.clipboard().text()
    win.paste()
    assert len(scene.slide.shapes) == initial_count + 1

    # Alignment & bullets during text edit
    item = scene.get_shape_item("t2")
    item.setSelected(True)
    ed = item.start_text_editing()
    win.set_paragraph_align("center")
    assert ed.textCursor().blockFormat().alignment() == Qt.AlignmentFlag.AlignCenter
    win.toggle_bullets()
    ed.commit_and_finish()
    assert sh.text.paragraphs[0].props.get("bu", {}).get("t") == "char"

    # Picture crop preserves dict | None type (never bool)
    pic_item = scene.get_shape_item("p1")
    pic_item.setSelected(True)
    win.toggle_picture_crop()
    assert isinstance(pic.crop, dict)
    win.toggle_picture_crop()
    assert pic.crop is None

    # add_new_slide refreshes thumbnail strip & outline
    ws = win.presentation_view.workspace
    before_thumbs = ws.thumbnail_list.count()
    win.add_new_slide()
    assert len(win.presentation_view.presentation.slides) == before_thumbs + 1
    assert ws.thumbnail_list.count() == before_thumbs + 1
