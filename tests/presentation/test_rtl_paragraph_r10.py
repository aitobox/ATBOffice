# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1078: right-to-left paragraphs keep ``rtl="1"`` and start at the right."""

from __future__ import annotations

import io
from typing import Any

import pytest
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.io.writer_text import paragraph_to_xml
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.models.text import BulletInfo, Paragraph, TextBody, TextRun
from atboffice.modules.presentation.views.shape_item import ShapeGraphicsItem
from atboffice.modules.presentation.views.text_direction import is_right_to_left, start_margin
from atboffice.modules.presentation.views.text_editor import ShapeTextEditorItem
from atboffice.vfs import etree as ET
from tests.presentation.pptx_r9_helpers import CRAFT, NS, SLIDE, edited, load, part, save

DECK = "rightToLeftParagraph"
SQUARE = "\u25a0"


def _body(text: str = "Text", **props: Any) -> TextBody:
    base = {
        "marL": 40.0,
        "indent": -40.0,
        "algn": "r",
        "bu": BulletInfo(type="char", char=SQUARE, color="#FF0000").to_dict(),
    }
    para = Paragraph(props={**base, **props}, runs=[TextRun(text=text, size=20, color="#0000FF")])
    return TextBody(paragraphs=[para], insets=(0.0, 0.0, 0.0, 0.0))


def _spans(body: TextBody, bullet: str = "#0000FF") -> tuple[int, int, int]:
    """Left and right edge of the ink in a box 300 wide, and the widest gap's middle."""
    image = QImage(300, 100, QImage.Format.Format_RGB32)
    image.fill(QColor("#FFFFFF"))
    painter = QPainter(image)
    ShapeTextEditorItem.render_static_text(painter, body, QRectF(0, 0, 300, 100), QColor)
    painter.end()
    columns = [
        x for x in range(300) if any(image.pixelColor(x, y).lightness() < 200 for y in range(28))
    ]
    gaps = [(b - a, (a + b) // 2) for a, b in zip(columns, columns[1:])]
    return columns[0], columns[-1], max(gaps)[1]


def test_the_direction_is_read_and_saved() -> None:
    (para,) = load(DECK).slides[0].shapes[0].text.paragraphs
    assert para.rtl is True
    before, after, data = edited(DECK)
    for slide in (before, after, part(save(read_pptx(io.BytesIO(data))))):
        props = slide.find(".//a:pPr", NS)
        assert (props.get("rtl"), props.get("algn")) == ("1", "r")
        assert (props.get("marL"), props.get("indent")) == ("457200", "-457200")


def test_the_bullet_stands_at_the_right(qapp) -> None:
    left, right, gap = _spans(_body(rtl=True))
    assert right > 285  # the bullet, at the edge of the box
    assert 245 < gap < 290  # the text ends 40 points in
    assert left > 200
    left, right, gap = _spans(_body(rtl=None, algn="l"))
    assert left < 15 and 10 < gap < 50


@pytest.mark.parametrize(("algn", "at_left"), [("l", True), ("r", False)])
def test_alignment_names_the_side_of_the_box(qapp, algn, at_left) -> None:
    left, right, _gap = _spans(_body(rtl=True, algn=algn, bu={"t": "none"}, marL=0.0, indent=0.0))
    assert (left < 10) is at_left
    assert (right > 290) is not at_left


def test_wrapped_lines_keep_the_margin_at_the_right(qapp) -> None:
    body = _body("words " * 12, rtl=True)
    editor = _editor(body)
    layout = editor.document().begin().layout()
    assert layout.lineCount() > 1
    second = layout.lineAt(1).naturalTextRect()
    assert second.right() <= editor.document().textWidth() - 39


def _editor(body: TextBody) -> ShapeTextEditorItem:
    shape = Shape(id="s", type="text", w=300, h=100, text=body)
    return ShapeTextEditorItem(ShapeGraphicsItem(shape))


def test_editing_keeps_the_direction(qapp) -> None:
    editor = _editor(_body(rtl=True))
    fmt = editor.document().begin().blockFormat()
    assert is_right_to_left(fmt) and start_margin(fmt) == 40.0 and fmt.leftMargin() == 0.0
    (para,) = editor.to_text_body().paragraphs
    assert (para.rtl, para.props["algn"]) == (True, "r")

    for code in ("l", "ctr", "r"):
        editor.set_alignment(code)
        fmt = editor.document().begin().blockFormat()
        assert fmt.alignment() & Qt.AlignmentFlag.AlignAbsolute
        assert editor.to_text_body().paragraphs[0].props["algn"] == code
    editor.document().undo()  # the alignment and its side are one step
    assert editor.to_text_body().paragraphs[0].props["algn"] == "ctr"

    editor.set_bullet_type("none")
    fmt = editor.document().begin().blockFormat()
    assert (fmt.leftMargin(), fmt.rightMargin()) == (0.0, 0.0)
    editor.set_bullet_type("char")
    fmt = editor.document().begin().blockFormat()
    assert fmt.leftMargin() == 0.0 and fmt.rightMargin() > 0.0


def test_left_to_right_paragraphs_are_laid_out_as_before(qapp) -> None:
    for rtl in (None, False):
        editor = _editor(_body(rtl=rtl))
        fmt = editor.document().begin().blockFormat()
        assert not is_right_to_left(fmt)
        assert not fmt.alignment() & Qt.AlignmentFlag.AlignAbsolute
        assert (fmt.leftMargin(), fmt.rightMargin()) == (40.0, 0.0)


@pytest.mark.parametrize(("value", "written"), [(True, "1"), (False, "0"), (None, None)])
def test_only_a_direction_that_is_said_is_written(value, written) -> None:
    para = Paragraph(runs=[TextRun(text="x")])
    para.rtl = value
    assert para.rtl is value
    assert Paragraph.from_dict(para.to_dict()).rtl is value
    root = ET.fromstring(f'<x xmlns:a="{NS["a"]}">{paragraph_to_xml(para)}</x>')
    props = root.find(".//a:pPr", NS)
    assert (props.get("rtl") if props is not None else None) == written


def _deck(old: bytes, new: bytes) -> bytes:
    import zipfile

    (source,) = CRAFT.glob(f"*{DECK}.pptx")
    out = io.BytesIO()
    with zipfile.ZipFile(source) as src, zipfile.ZipFile(out, "w") as dst:
        for name in src.namelist():
            data = src.read(name)
            if name == SLIDE:
                assert old in data
                data = data.replace(old, new)
            dst.writestr(name, data)
    return out.getvalue()


def test_the_direction_comes_from_the_list_style() -> None:
    def direction(deck: bytes) -> bool | None:
        shape = read_pptx(io.BytesIO(deck)).slides[0].shapes[0]
        return shape.text.paragraphs[0].rtl

    plain = _deck(b' algn="r" rtl="1"', b' algn="r"')
    assert direction(plain) is False  # what its lstStyle says
    first_level = b'<a:lvl1pPr marL="0" algn="l" defTabSz="914400" rtl="%d"'
    turned = _deck(first_level % 0, first_level % 1)
    assert direction(turned) is True
    both = _deck(b' algn="r" rtl="1"', b' algn="r" rtl="0"')
    assert direction(both) is False
