# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1279: the text of an arrow stays in its shaft."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QImage, QPainter

from atboffice.drawing.preset_geometries.text_rect import preset_text_rect, text_area
from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.views.shape_item import ShapeGraphicsItem
from atboffice.modules.presentation.views.text_editor import ShapeTextEditorItem
from tests.presentation.pptx_r9_helpers import fixture, load, with_parts

DECK = "tdf149551_vert_and_padding"


def _near(rect: QRectF, *wanted: float) -> bool:
    return rect.getRect() == pytest.approx(wanted, abs=0.01)


def test_the_text_rect_of_each_arrow() -> None:
    guides = {"adj1": 60000.0, "adj2": 50000.0}  # heads 50 long on a 200 x 100 arrow

    def rect(geom: str, w: float = 200, h: float = 100, *flips: bool) -> QRectF:
        return preset_text_rect(geom, w, h, *flips, adjustments=guides)

    assert _near(rect("rightArrow"), 0, 20, 170, 60)
    assert _near(rect("leftArrow"), 30, 20, 170, 60)
    assert _near(rect("rightArrow", 200, 100, True), 30, 20, 170, 60)
    assert _near(rect("leftRightArrow"), 30, 20, 140, 60)
    assert _near(rect("downArrow", 100, 200), 20, 0, 60, 170)
    assert _near(rect("upArrow", 100, 200), 20, 30, 60, 170)
    assert _near(rect("upDownArrow", 100, 200), 20, 30, 60, 140)


def test_guides_are_limited_and_may_be_missing() -> None:
    assert _near(preset_text_rect("rightArrow", 200, 100), 0, 25, 175, 50)
    wild = {"adj1": 250000.0, "adj2": 900000.0}
    assert _near(preset_text_rect("rightArrow", 200, 100, adjustments=wild), 0, 0, 0, 100)
    assert _near(preset_text_rect("rightArrow", 0, 0), 0, 0, 0, 0)
    assert _near(preset_text_rect("rect", 200, 100, adjustments=wild), 0, 0, 200, 100)


def test_the_columns_stand_inside_both_shafts(qapp) -> None:
    pres = load(DECK)
    for shape in pres.slides[0].shapes[:2]:
        assert shape.geom == "rightArrow" and shape.text.vert in ("vert", "vert270")
        image = QImage(round(shape.w), round(shape.h), QImage.Format.Format_ARGB32)
        image.fill(0)
        painter = QPainter(image)
        ShapeGraphicsItem(shape)._paint_text(painter, shape.w, shape.h)
        painter.end()
        rows = [
            y
            for y in range(image.height())
            if any(image.pixelColor(x, y).alpha() > 60 for x in range(image.width()))
        ]
        shaft = preset_text_rect(shape.geom, shape.w, shape.h, adjustments=shape.adj)
        assert rows and shaft.top() <= rows[0] and rows[-1] <= shaft.bottom() + 1
        assert rows[-1] - rows[0] > 0.5 * shaft.height()


def test_the_editor_uses_the_same_frame(qapp) -> None:
    shape = load(DECK).slides[0].shapes[0]
    editor = ShapeTextEditorItem(ShapeGraphicsItem(shape))
    frame = preset_text_rect(shape.geom, shape.w, shape.h, adjustments=shape.adj)
    assert editor._text_frame(shape.w, shape.h) == frame


def test_an_arrow_of_a_diagram_keeps_the_place_its_drawing_gives_the_text() -> None:
    sp = (
        '<dsp:sp modelId="{1}"><dsp:nvSpPr><dsp:cNvPr id="0" name=""/><dsp:cNvSpPr/></dsp:nvSpPr>'
        '<dsp:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="2540000" cy="1270000"/></a:xfrm>'
        '<a:prstGeom prst="rightArrow"><a:avLst/></a:prstGeom></dsp:spPr><dsp:txBody>'
        '<a:bodyPr lIns="0" tIns="0" rIns="0" bIns="0"/><a:p><a:r><a:t>Go</a:t></a:r></a:p>'
        '</dsp:txBody><dsp:txXfrm><a:off x="127000" y="254000"/><a:ext cx="1905000" cy="762000"/>'
        "</dsp:txXfrm></dsp:sp></dsp:spTree>"
    )

    def drawn(data: bytes) -> bytes:
        return data.replace(b"</dsp:spTree>", sp.encode())

    deck = with_parts(fixture("smartart-missing-bullet"), {"ppt/diagrams/drawing1.xml": drawn})
    (diagram,) = [s for s in read_pptx(deck).slides[0].shapes if s.sa]
    (arrow,) = diagram.kids
    left, top, right, bottom = arrow.text.insets
    frame = preset_text_rect(arrow.geom, arrow.w, arrow.h, adjustments=arrow.adj)
    placed = frame.adjusted(left, top, -right, -bottom)
    assert _near(placed, 10, 20, 150, 60)


def test_a_thin_arrow_keeps_its_text_in_the_middle() -> None:
    insets = (7.2, 3.6, 7.2, 3.6)
    frame = preset_text_rect("rightArrow", 120, 20)
    area = text_area(frame, insets, 120, 20)
    assert (area.center().y(), area.height()) == (10.0, 10.0)
    # Other shapes keep the area they had, which grows downwards.
    assert text_area(QRectF(0, 0, 120, 8), insets, 120, 8) == QRectF(7.2, 3.6, 105.6, 10.0)


@pytest.mark.parametrize("guides", [(100000.0, 100000.0), (0.0, 50000.0), (50000.0, 50000.0)])
def test_an_arrow_that_grows_with_its_text_can_be_edited(qapp, guides) -> None:
    shape = load(DECK).slides[0].shapes[0]
    shape.w, shape.h = 200.0, 100.0
    shape.adj = dict(zip(("adj1", "adj2"), guides, strict=True))
    shape.text.autofit, shape.text.vert = "shape", None
    shape.text.insets = (7.2, 3.6, 7.2, 3.6)
    editor = ShapeTextEditorItem(ShapeGraphicsItem(shape))
    editor.setPlainText("Go")
    assert 0.0 < shape.w < 2000.0 and 0.0 < shape.h < 2000.0
