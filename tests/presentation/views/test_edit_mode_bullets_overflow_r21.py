# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1369: opening a text for editing moves neither its bullets nor its lines."""

from __future__ import annotations

import pytest
from PySide6.QtGui import QTextCursor

from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.models.text import Paragraph, TextBody, TextRun
from atboffice.modules.presentation.views.editor_blocks import bullet_start
from tests.presentation.pptx_r9_helpers import load
from tests.presentation.views.edit_mode_helpers import (
    extent,
    ink,
    likeness,
    picture,
    scene_of,
    scene_with,
)

WORDS = "Untragbare Arbeitsbedingungen und lange Zeilen, die umbrechen"


def _para(text: str, size: float = 20.0, **props) -> Paragraph:
    run = TextRun(text=text, size=size, color="#000000", font="Arial")
    return Paragraph(level=0, props={"algn": "l", **props}, runs=[run])


def _box(*paragraphs: Paragraph, h: float = 300.0) -> Shape:
    text = TextBody(paragraphs=list(paragraphs))
    return Shape(id="t", type="text", x=40, y=40, w=300, h=h, text=text)


BULLET = {"bu": {"t": "char", "ch": "•"}, "marL": 27.0, "indent": -27.0}
NUMBER = {"bu": {"t": "auto", "scheme": "arabicPeriod"}, "marL": 27.0, "indent": -27.0}
LISTS = {
    "bullets": [_para(WORDS, **BULLET), _para("Kobalterz", **BULLET)],
    "numbers": [_para(w, **NUMBER) for w in ("V1", "V2", WORDS)],
    "wide numbers": [
        _para("V", bu={"t": "auto", "scheme": "arabicPeriod", "start": 100}, marL=18, indent=-18)
    ],
    "no room": [_para("V", bu={"t": "char", "ch": "•"}, marL=0.0, indent=0.0)],
    "spacing": [
        _para("A", spcAft={"pts": 10.0}),
        _para("B", spcBef={"pct": 50.0}, lnSpc={"pct": 150.0}),
        _para(WORDS, lnSpc={"pts": 30.0}),
    ],
    "sizes": [
        Paragraph(
            level=0,
            props={"algn": "l"},
            runs=[
                TextRun(text="small ", size=12.0, color="#000000", font="Arial"),
                TextRun(text="LARGE", size=40.0, color="#000000", font="Arial"),
            ],
        ),
        _para("after"),
    ],
}


@pytest.mark.parametrize("name", LISTS)
def test_the_text_does_not_jump(qapp, name: str) -> None:
    shape = _box(*LISTS[name])
    scene = scene_with(shape)
    idle = ink(picture(scene, shape))
    scene.get_shape_item(shape.id).start_text_editing()
    assert likeness(idle, ink(picture(scene, shape))) > 0.9


@pytest.mark.parametrize(
    ("deck", "index"), [("tdf173712-liststyle", 1), ("main_ppr_fontalgn_t", 0)]
)
def test_the_decks_look_alike_idle_and_edited(qapp, deck: str, index: int) -> None:
    pres = load(deck)
    shape = pres.slides[0].shapes[index]
    scene = scene_of(pres)
    idle = ink(picture(scene, shape, room=0.0))
    editor = scene.get_shape_item(shape.id).start_text_editing()
    edited = ink(picture(scene, shape, room=0.0))
    assert likeness(idle, edited) > 0.9
    assert abs(extent(idle)[3] - extent(edited)[3]) <= 1
    bottom = editor.pos().y() + editor.document().size().height()
    assert bottom <= shape.h + 0.5


def test_opening_a_text_is_no_edit(qapp) -> None:
    shape = _box(*LISTS["bullets"])
    scene = scene_with(shape)
    editor = scene.get_shape_item(shape.id).start_text_editing()
    assert not editor.document().isModified() and not editor.document().isUndoAvailable()
    kept = [p.props for p in editor.to_text_body().paragraphs]
    assert all((p["marL"], p["indent"]) == (27.0, -27.0) for p in kept)
    block = editor.document().firstBlock().blockFormat()
    assert (block.leftMargin(), block.textIndent(), bullet_start(block)) == (27.0, 0.0, 0.0)


def _line_heights(editor) -> list[float]:
    doc = editor.document()
    return [doc.findBlockByNumber(i).blockFormat().lineHeight() for i in range(doc.blockCount())]


def test_lines_grow_with_text_made_larger_and_undo_takes_one_step(qapp) -> None:
    shape = _box(_para("one"), _para("two"))
    scene = scene_with(shape)
    editor = scene.get_shape_item(shape.id).start_text_editing()
    assert _line_heights(editor) == pytest.approx([24.0, 24.0])
    cursor = QTextCursor(editor.document().firstBlock())
    cursor.select(QTextCursor.SelectionType.BlockUnderCursor)
    editor.setTextCursor(cursor)
    editor.set_font_size(40.0)
    assert _line_heights(editor) == pytest.approx([48.0, 24.0])
    editor.document().undo()
    assert _line_heights(editor) == pytest.approx([24.0, 24.0])
    assert [p.runs[0].size for p in editor.to_text_body().paragraphs] == [20.0, 20.0]
    assert not editor.document().isUndoAvailable()
    editor.document().redo()
    assert _line_heights(editor) == pytest.approx([48.0, 24.0])


def test_typing_undoes_in_one_step(qapp) -> None:
    shape = _box(_para("one"))
    scene = scene_with(shape)
    editor = scene.get_shape_item(shape.id).start_text_editing()
    editor.textCursor().insertText(" " + WORDS)
    editor.document().undo()
    assert editor.toPlainText() == "one"


def test_a_new_bullet_stands_beside_its_text(qapp) -> None:
    shape = _box(_para("Kobalterz"))
    scene = scene_with(shape)
    editor = scene.get_shape_item(shape.id).start_text_editing()
    editor.set_bullet_type("char")
    block = editor.document().firstBlock().blockFormat()
    assert block.leftMargin() > 10 and bullet_start(block) == 0.0
    edited = ink(picture(scene, shape))
    editor.commit_and_finish()
    assert shape.text.paragraphs[0].props["bu"]["t"] == "char"
    scene.clearSelection()
    assert min(x for x, _y in edited) == min(x for x, _y in ink(picture(scene, shape)))
