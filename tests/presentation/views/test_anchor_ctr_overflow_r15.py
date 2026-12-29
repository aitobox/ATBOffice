# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1208: centred text taller than its box runs out of it above and below alike."""

from __future__ import annotations

from typing import Any

import pytest
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QImage, QPainter

from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.models.text import Paragraph, TextBody, TextRun
from atboffice.modules.presentation.views.shape_item import ShapeGraphicsItem
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from atboffice.modules.presentation.views.text_editor import ShapeTextEditorItem, anchor_offset
from tests.presentation.pptx_r9_helpers import load

DECK = "tdf145528_SmartArt_Matrix"
BOX = QRectF(100, 100, 100, 40)


def _body(anchor: str, lines: int, vert: str | None = None) -> TextBody:
    run = {"size": 20.0, "color": "#000000", "font": "Arial"}
    paragraphs = [
        Paragraph(level=0, props={"algn": "ctr"}, runs=[TextRun(text="HHH", **run)])
        for _ in range(lines)
    ]
    return TextBody(anchor=anchor, insets=(0.0,) * 4, paragraphs=paragraphs, vert=vert)


def _ink(body: TextBody, box: QRectF = BOX) -> tuple[int, int, int, int]:
    """The left, top, right and bottom of what ``body`` paints for ``box``."""
    image = QImage(300, 300, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.white)
    painter = QPainter(image)
    ShapeTextEditorItem.render_static_text(painter, body, box)
    painter.end()
    dark = [
        (x, y) for x in range(300) for y in range(300) if image.pixelColor(x, y).lightness() < 128
    ]
    xs, ys = [x for x, _y in dark], [y for _x, y in dark]
    return min(xs), min(ys), max(xs), max(ys)


@pytest.mark.parametrize(
    ("anchor", "text_h", "offset"),
    [("ctr", 20, 10), ("ctr", 40, 0), ("ctr", 100, -30), ("b", 20, 20), ("b", 100, 0), ("t", 9, 0)],
)
def test_where_text_starts(anchor: str, text_h: float, offset: float) -> None:
    assert anchor_offset(anchor, 40.0, text_h) == offset


def test_tall_centred_text_overflows_both_ways(qapp: Any) -> None:
    _left, top, _right, bottom = _ink(_body("ctr", 5))
    assert top < BOX.top() - 20 and bottom > BOX.bottom() + 20
    assert (top + bottom) / 2 == pytest.approx(BOX.center().y(), abs=4)


def test_text_that_fits_and_other_anchors_stay(qapp: Any) -> None:
    _left, top, _right, bottom = _ink(_body("ctr", 1))
    assert (top + bottom) / 2 == pytest.approx(BOX.center().y(), abs=4)
    for anchor in ("t", "b"):
        assert _ink(_body(anchor, 5))[1] >= BOX.top()


def test_turned_text_overflows_both_ways(qapp: Any) -> None:
    box = QRectF(130, 100, 40, 100)
    left, _top, right, _bottom = _ink(_body("ctr", 5, vert="vert"), box)
    assert left < box.left() - 20 and right > box.right() + 20
    assert (left + right) / 2 == pytest.approx(box.center().x(), abs=4)


def test_a_shadow_stays_with_its_text(qapp: Any) -> None:
    body = _body("ctr", 5)
    plain = _ink(body)
    for para in body.paragraphs:
        para.runs[0].shadow = True
    shadowed = _ink(body)
    assert all(abs(a - b) <= 4 for a, b in zip(plain, shadowed, strict=True))


def test_the_editor_opens_where_the_text_is_shown(qapp: Any) -> None:
    shape = Shape(id="s", type="text", x=0, y=0, w=100, h=40, text=_body("ctr", 5))
    editor = ShapeTextEditorItem(ShapeGraphicsItem(shape))
    height = editor.document().size().height()
    assert height > 40
    assert editor.pos().y() == pytest.approx((40 - height) / 2)


def test_the_smiley_is_inside_its_box(qapp: Any) -> None:
    pres = load(DECK)
    image = render_slide_high_fidelity(pres.slides[0], pres, 960, round(960 * pres.h / pres.w))
    k = 960 / pres.w
    (frame,) = pres.slides[0].shapes
    box = next(kid for kid in frame.kids if kid.text.plain_text == "\u263a")
    inside = range(round((box.x + 20) * k), round((box.x + box.w - 20) * k))
    rows = [
        y
        for y in range(round((box.y - 30) * k), round((box.y + box.h + 30) * k))
        if any(max(image.pixelColor(x, y).getRgb()[:3]) < 40 for x in inside)
    ]
    assert min(rows) > box.y * k and max(rows) < (box.y + box.h) * k
