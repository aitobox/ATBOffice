# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Tests for #539: Outline hierarchy/cursor, Slide Sorter sync/undo, comments & views."""

from __future__ import annotations

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QKeyEvent
from PySide6.QtTest import QTest

from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.shape import Fill, PlaceholderInfo, Shape
from atboffice.modules.presentation.models.slide import Slide
from atboffice.modules.presentation.models.text import Paragraph, TextBody, TextRun
from atboffice.modules.presentation.views.workspace import OutlineEditorWidget
from atboffice.ui.shell.lectern_window import LecternWindow


def _make_outline_deck() -> Presentation:
    pres = Presentation(title="Outline Deck")
    s1 = Slide(
        id="s1",
        shapes=[
            Shape(
                id="s1_title",
                type="text",
                x=40,
                y=20,
                w=400,
                h=60,
                placeholder=PlaceholderInfo(type="title", idx=0),
                text=TextBody.from_plain_text("Slide One Title"),
            ),
            Shape(
                id="s1_body",
                type="text",
                x=40,
                y=100,
                w=400,
                h=200,
                placeholder=PlaceholderInfo(type="body", idx=1),
                text=TextBody(
                    paragraphs=[
                        Paragraph(level=0, runs=[TextRun(text="Top Item")]),
                        Paragraph(level=1, runs=[TextRun(text="Nested Item")]),
                        Paragraph(level=2, runs=[TextRun(text="Deep Item")]),
                    ]
                ),
            ),
        ],
    )
    s2 = Slide(
        id="s2",
        shapes=[
            Shape(
                id="s2_title",
                type="text",
                x=40,
                y=20,
                w=400,
                h=60,
                placeholder=PlaceholderInfo(type="title", idx=0),
                text=TextBody.from_plain_text("Slide Two Title"),
            ),
            Shape(
                id="s2_body",
                type="text",
                x=40,
                y=100,
                w=400,
                h=200,
                placeholder=PlaceholderInfo(type="body", idx=1),
                text=TextBody(
                    paragraphs=[
                        Paragraph(level=0, runs=[TextRun(text="Second Slide Bullet")]),
                    ]
                ),
            ),
        ],
    )
    pres.slides = [s1, s2]
    return pres


def test_outline_preserves_hierarchy_and_cursor_navigation(qapp, qtbot) -> None:
    pres = _make_outline_deck()
    widget = OutlineEditorWidget()
    qtbot.addWidget(widget)
    widget.reload(pres)

    lines = widget.to_plain_text().splitlines()
    assert lines[0] == "[1] Slide One Title"
    assert lines[1] == "    • Top Item"
    assert lines[2] == "        • Nested Item"
    assert lines[3] == "            • Deep Item"
    assert lines[4] == "[2] Slide Two Title"
    assert lines[5] == "    • Second Slide Bullet"

    # Clicking/moving cursor onto a body bullet under slide 2 selects slide index 1
    selected: list[int] = []
    widget.slide_selected.connect(selected.append)
    block5 = widget.editor.document().findBlockByNumber(5)
    cursor = widget.editor.textCursor()
    cursor.setPosition(block5.position())
    widget.editor.setTextCursor(cursor)
    QTest.qWait(20)
    assert 1 in selected

    # Promote Deep Item (block 3, level 2 -> level 1) and move it up
    block3 = widget.editor.document().findBlockByNumber(3)
    c2 = widget.editor.textCursor()
    c2.setPosition(block3.position())
    widget.editor.setTextCursor(c2)
    assert widget.promote_demote_current(-1) is True
    assert pres.slides[0].shapes[1].text.paragraphs[2].level == 1

    assert widget.move_current_paragraph(-1) is True
    assert [p.to_plain_text() for p in pres.slides[0].shapes[1].text.paragraphs] == [
        "Top Item",
        "Deep Item",
        "Nested Item",
    ]


def test_outline_show_formatting_toggles_inner_editor_font(qapp, qtbot) -> None:
    win = LecternWindow()
    qtbot.addWidget(win)
    ws = win.presentation_view.workspace
    outline_widget = ws.outline_editor
    assert outline_widget.show_formatting is True

    win.lectern_commands.toggle_show_formatting()
    assert outline_widget.show_formatting is False
    assert outline_widget.editor.font().family() == "Courier New"

    win.lectern_commands.toggle_show_formatting()
    assert outline_widget.show_formatting is True
    assert outline_widget.editor.font().family() != "Courier New"


def test_sorter_selection_keyboard_hide_and_undo(qapp, qtbot) -> None:
    win = LecternWindow()
    qtbot.addWidget(win)
    pres = _make_outline_deck()
    win.presentation_view.load_presentation(pres)
    ws = win.presentation_view.workspace
    ws.set_view_mode("sorter")

    # Selecting slide 1 in sorter updates workspace current_slide_index
    ws.sorter_view.select_slide(1)
    assert ws.current_slide_index == 1

    # Hide slide from window handler in sorter mode toggles & emits dirty/undo
    win.toggle_hide_slide()
    assert pres.slides[1].hidden is True
    assert win.is_modified is True

    # Copy + Paste via keyPressEvent
    ws.sorter_view.keyPressEvent(
        QKeyEvent(
            QKeyEvent.Type.KeyPress,
            Qt.Key.Key_C,
            Qt.KeyboardModifier.ControlModifier,
        )
    )
    ws.sorter_view.keyPressEvent(
        QKeyEvent(
            QKeyEvent.Type.KeyPress,
            Qt.Key.Key_V,
            Qt.KeyboardModifier.ControlModifier,
        )
    )
    assert len(pres.slides) == 3

    # Delete key deletes selected slide
    ws.sorter_view.keyPressEvent(
        QKeyEvent(
            QKeyEvent.Type.KeyPress,
            Qt.Key.Key_Delete,
            Qt.KeyboardModifier.NoModifier,
        )
    )
    assert len(pres.slides) == 2

    # Cut key cuts slide out
    ws.sorter_view.select_slide(1)
    ws.sorter_view.keyPressEvent(
        QKeyEvent(
            QKeyEvent.Type.KeyPress,
            Qt.Key.Key_X,
            Qt.KeyboardModifier.ControlModifier,
        )
    )
    assert len(pres.slides) == 1

    # Undo restores the cut slide
    win.history.flush()
    win.undo()
    assert len(ws.presentation.slides) == 2


def test_comment_add_move_edit_delete_emit_content_edited(qapp, qtbot) -> None:
    win = LecternWindow()
    qtbot.addWidget(win)
    ws = win.presentation_view.workspace
    scene = ws.scene
    edits: list[str] = []
    scene.contentEdited.connect(lambda: edits.append("edited"))

    cm = scene.add_comment_at(100.0, 120.0, "Initial comment")
    assert len(edits) == 1

    markers = scene.get_comment_markers()
    assert len(markers) == 1
    markers[0].setPos(QPointF(150.0, 160.0))
    assert cm.x == 150.0 and cm.y == 160.0
    assert len(edits) == 2

    ws.canvas_view.show_comment_card(cm)
    assert ws.canvas_view._active_card is not None
    ws.canvas_view._active_card.text_edit.setPlainText("Edited comment text")
    assert cm.text == "Edited comment text"
    assert len(edits) == 3

    scene.remove_comment(cm)
    assert len(edits) == 4


def test_view_grid_and_color_modes(qapp, qtbot) -> None:
    win = LecternWindow()
    qtbot.addWidget(win)
    ws = win.presentation_view.workspace
    ws.current_slide.shapes.append(
        Shape(
            id="color_box",
            type="shape",
            geom="rect",
            x=100,
            y=100,
            w=240,
            h=140,
            fill=Fill.solid("#E04040"),
        )
    )
    ws.scene.load_slide(ws.current_slide)
    win.resize(900, 620)
    win.show()
    QTest.qWait(30)

    win.toggle_grid()
    assert ws.show_grid is True
    assert ws.scene.show_grid is True
    win.toggle_grid()
    assert ws.show_grid is False

    # Color mode renders red pixel, grayscale renders R==G==B, B/W renders 0 or 255 channels
    win.set_view_color_mode("grayscale")
    assert ws.canvas_view.view_color_mode == "grayscale"
    gray_img = ws.canvas_view.grab().toImage()
    # Sample center pixel of viewport
    c_gray: QColor = gray_img.pixelColor(gray_img.width() // 2, gray_img.height() // 2)
    assert c_gray.red() == c_gray.green() == c_gray.blue()

    win.set_view_color_mode("bw")
    assert ws.canvas_view.view_color_mode == "bw"
    bw_img = ws.canvas_view.grab().toImage()
    c_bw: QColor = bw_img.pixelColor(bw_img.width() // 2, bw_img.height() // 2)
    assert c_bw.red() in (0, 255) and c_bw.green() in (0, 255) and c_bw.blue() in (0, 255)

    win.set_view_color_mode("color")
    assert ws.canvas_view.view_color_mode == "color"
