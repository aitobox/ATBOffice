# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1370: text in vertical columns stays in them while it is edited."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QInputMethodEvent, QKeyEvent

from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.models.text import Paragraph, TextBody, TextRun
from tests.presentation.pptx_r9_helpers import load
from tests.presentation.views.edit_mode_helpers import (
    ink,
    likeness,
    picture,
    scene_of,
    scene_with,
)

Key = Qt.Key
SHIFT = Qt.KeyboardModifier.ShiftModifier


def _shape(*texts: str, vert: str = "eaVert", h: float = 110.0, **body) -> Shape:
    paragraphs = [
        Paragraph(
            level=0,
            props={"algn": "l"},
            runs=[TextRun(text=text, size=20.0, color="#000000", font="Arial")] if text else [],
        )
        for text in texts
    ]
    insets = (5.0, 5.0, 5.0, 5.0)
    text = TextBody(paragraphs=paragraphs, vert=vert, insets=insets, **body)
    return Shape(id="v", type="shape", geom="rect", x=40, y=40, w=200, h=h, text=text)


@pytest.fixture
def opened(qapp):
    scenes = []

    def start(shape: Shape):
        scene = scene_with(shape)
        scenes.append(scene)
        editor = scene.get_shape_item(shape.id).start_text_editing()
        return editor

    return start


def _press(editor, key: Qt.Key, modifiers=Qt.KeyboardModifier.NoModifier, text: str = "") -> None:
    editor.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, key, modifiers, text))


def _caret_to(editor, place: int) -> None:
    cursor = editor.textCursor()
    cursor.setPosition(place)
    editor.setTextCursor(cursor)


def test_the_deck_looks_alike_idle_and_edited(qapp) -> None:
    pres = load("tdf151008_eaVertAnchor")
    shape = pres.slides[0].shapes[5]
    assert shape.text.vert == "eaVert"
    scene = scene_of(pres)
    idle = ink(picture(scene, shape, room=0.0))
    scene.get_shape_item(shape.id).start_text_editing()
    assert likeness(idle, ink(picture(scene, shape, room=0.0))) > 0.95


@pytest.mark.parametrize("vert", ["eaVert", "mongolianVert", "wordArtVert", "wordArtVertRtl"])
@pytest.mark.parametrize("anchor", ["t", "ctr", "b"])
def test_opening_does_not_move_the_columns(qapp, vert: str, anchor: str) -> None:
    shape = _shape("国字国字国字 abc", "二", vert=vert, anchor=anchor)
    scene = scene_with(shape)
    idle = ink(picture(scene, shape))
    editor = scene.get_shape_item(shape.id).start_text_editing()
    assert likeness(idle, ink(picture(scene, shape))) > 0.9
    assert not editor.document().isModified()
    assert editor.to_text_body().vert == vert


def test_arrows_follow_the_columns(opened) -> None:
    editor = opened(_shape("国字国字国字国字"))  # five in a column of 100 points
    _caret_to(editor, 1)
    _press(editor, Key.Key_Down)
    assert editor.textCursor().position() == 2
    _press(editor, Key.Key_Left)  # the next column, at the same height
    assert editor.textCursor().position() == 7
    _press(editor, Key.Key_Right)
    assert editor.textCursor().position() == 2
    _press(editor, Key.Key_Right)  # there is none further right
    assert editor.textCursor().position() == 2
    _press(editor, Key.Key_Up, SHIFT)
    assert editor.textCursor().selectedText() == "字"
    _press(editor, Key.Key_Home)
    assert editor.textCursor().position() == 0


def test_a_click_puts_the_caret_between_characters(opened) -> None:
    editor = opened(_shape("国字国", "", "二三"))
    for place in (1, 2, 3, 4, 5, 6):
        _caret_to(editor, place)
        caret = editor.caret()
        assert caret.width() > 10.0
        editor._move_cursor_to(QPointF(caret.center().x(), caret.top() + 1.0), False)
        assert editor.textCursor().position() == place


def test_characters_outside_the_basic_plane_count_twice(opened) -> None:
    editor = opened(_shape("𠮷野"))
    _caret_to(editor, 2)
    after_first = editor.caret()
    editor._move_cursor_to(QPointF(after_first.center().x(), after_first.top() + 1.0), False)
    assert editor.textCursor().position() == 2


def test_typing_and_undo_work_in_columns(opened) -> None:
    editor = opened(_shape("国"))
    _caret_to(editor, 1)
    before = editor.caret().top()
    _press(editor, Key.Key_A, text="字")
    assert editor.toPlainText() == "国字"
    assert editor.caret().top() > before
    editor.document().undo()
    assert editor.toPlainText() == "国"
    editor.textCursor().insertText("字" * 40)
    assert editor.boundingRect().left() < 0  # out of the box, and still repainted


def test_what_is_being_composed_shows_in_the_column(opened) -> None:
    editor = opened(_shape("国国"))
    _caret_to(editor, 1)
    editor.inputMethodEvent(QInputMethodEvent("zi", []))
    shown = "".join(cell.text for column in editor.columns() for cell, _box in column.cells)
    assert shown == "国zi国" and editor.toPlainText() == "国国"
    at = editor.inputMethodQuery(Qt.InputMethodQuery.ImCursorRectangle)
    assert at == editor.caret()


def test_closing_keeps_the_size_and_the_direction(opened) -> None:
    shape = _shape("国字国字", autofit="shape")
    editor = opened(shape)
    editor.textCursor().insertText("国字" * 4)
    editor.commit_and_finish()
    assert (shape.w, shape.h, shape.text.vert) == (200, 110.0, "eaVert")
    assert shape.text.plain_text == "国字国字" + "国字" * 4


def test_level_text_keeps_the_arrows_of_qt(opened) -> None:
    editor = opened(_shape("one", vert=""))
    assert not editor.is_vertical()
    _caret_to(editor, 1)
    _press(editor, Key.Key_Right)
    assert editor.textCursor().position() == 2
