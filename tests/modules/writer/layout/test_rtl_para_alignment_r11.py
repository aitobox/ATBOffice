# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Alignment follows the direction a paragraph has once its styles are merged (#1107)."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path
from typing import Any

import pytest

from atboffice.modules.writer.commands.format import ParagraphFormatParams, apply_paragraph_format
from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.layout.pagination import paginate_document
from atboffice.modules.writer.models.document import Document, Paragraph
from atboffice.modules.writer.models.styles import resolve_p_props, resolve_p_props_readonly
from atboffice.modules.writer.views.canvas_view import WriterCanvasView
from atboffice.modules.writer.views.caret_controller import DocPos
from atboffice.vfs import etree as ET

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
CRAFT = Path(__file__).parents[3] / "docs/word/craft"
FIXTURE = CRAFT / "libreoffice__53f5397381a3__tdf106174_rtlParaAlign.docx"
#: Text and side in Word 2010, top to bottom.
SHOWN = [
    ("This is aligned to the center", "center"),
    ("This should inherit the alignment", "center"),
    ("This is aligned to the right", "right"),
    ("This one should inherit the alignment", "right"),
    ("RTL", "right"),
    ("RTL with end", "left"),
    ("RTLonRTL", "right"),
    ("RTLonRTL-Left", "right"),
    ("RTLonRTL-Right", "left"),
    ("RTLonRTL-Left with end", "left"),
    ("LTRonRTL-right", "right"),
    ("LTRonRTL", "left"),
    ("LTRonLTR", "left"),
    ("LTRonLTR-left with right", "right"),
]


def _text(para: Any) -> str:
    return "".join(r.text for r in para.runs if hasattr(r, "text"))


def _lines(doc: Document) -> list[tuple[str, str]]:
    frags = paginate_document(doc).pages[0].regions[0].columns[0].fragments
    return [(_text(f.paragraph), f.lines[0].jc) for f in frags]


def _para(doc: Document, text: str) -> Paragraph:
    return next(p for p in doc.main.blocks if _text(p) == text)


def _direction_and_jc(data: bytes, part: str) -> list[tuple[str | None, str | None]]:
    root = ET.fromstring(zipfile.ZipFile(io.BytesIO(data)).read(part))
    out = []
    for p_pr in root.iter(f"{W}pPr"):
        bidi, jc = p_pr.find(f"{W}bidi"), p_pr.find(f"{W}jc")
        on = None if bidi is None else str(bidi.get(f"{W}val", "1") not in ("0", "false"))
        out.append((on, None if jc is None else jc.get(f"{W}val")))
    return [pair for pair in out if pair != (None, None)]


def test_every_paragraph_is_on_the_side_word_puts_it() -> None:
    assert _lines(read_docx(FIXTURE)) == SHOWN


def test_both_ways_to_resolve_agree_and_repeat() -> None:
    doc = read_docx(FIXTURE)
    for _round in range(2):
        for para, (_name, side) in zip(doc.main.blocks, SHOWN, strict=True):
            assert resolve_p_props(doc, para).jc == side
            assert resolve_p_props_readonly(doc, para).jc == side


def test_saving_keeps_the_written_values() -> None:
    before = FIXTURE.read_bytes()
    after = write_docx(read_docx(FIXTURE))
    part = "word/document.xml"
    assert _direction_and_jc(after, part) == _direction_and_jc(before, part)
    written = {p for p in _direction_and_jc(before, "word/styles.xml")}
    assert written <= set(_direction_and_jc(after, "word/styles.xml"))
    assert _lines(read_docx(after)) == SHOWN


@pytest.mark.parametrize("side", ["left", "right", "center"])
@pytest.mark.parametrize("name", ["RTL", "RTL with end", "RTLonRTL-Left", "LTRonRTL-right"])
def test_a_chosen_side_is_a_side_of_the_page(name: str, side: str) -> None:
    doc = read_docx(FIXTURE)
    apply_paragraph_format(_para(doc, name), ParagraphFormatParams(alignment=side))
    assert dict(_lines(doc))[name] == side
    assert dict(_lines(read_docx(write_docx(doc))))[name] == side


@pytest.mark.parametrize("side", ["left", "right"])
def test_the_alignment_buttons_do_the_same(qtbot: Any, side: str) -> None:
    doc = read_docx(FIXTURE)
    view = WriterCanvasView(doc)
    qtbot.addWidget(view)
    for name in ("RTL", "RTL with end"):
        view.controller.set_pos(DocPos(_para(doc, name).id, 0))
        view.set_paragraph_alignment(side)
        assert dict(_lines(doc))[name] == side


def test_a_change_of_side_alone_is_laid_out_again() -> None:
    """The paragraph held "right" before and after, first as the end of the text."""
    doc = read_docx(FIXTURE)
    para = _para(doc, "RTL with end")
    assert para.p_pr.jc == "right" and dict(_lines(doc))["RTL with end"] == "left"
    para.p_pr.align("right")
    assert dict(_lines(doc))["RTL with end"] == "right"


@pytest.mark.parametrize(
    ("name", "side"),
    [("RTL with end", "right"), ("RTL", "left"), ("This is aligned to the center", "left")],
)
def test_every_visible_change_of_side_can_be_undone(qtbot: Any, name: str, side: str) -> None:
    doc = read_docx(FIXTURE)
    view = WriterCanvasView(doc)
    qtbot.addWidget(view)
    before = dict(_lines(view.doc))[name]
    view.controller.set_pos(DocPos(_para(view.doc, name).id, 0))
    view.set_paragraph_alignment(side)
    assert dict(_lines(view.doc))[name] == side
    view.undo()
    assert dict(_lines(view.doc))[name] == before
