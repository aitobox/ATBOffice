# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1205: path gradients, see-through stops and the details of outlines on text runs."""

from __future__ import annotations

from typing import Any

import pytest
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QGradient, QImage, QPainter

from atboffice.modules.presentation.models.text import TextRun, drawn_outline, outline_from_dict
from atboffice.modules.presentation.views.shape_item import ShapeGraphicsItem
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from atboffice.modules.presentation.views.text_editor import ShapeTextEditorItem
from atboffice.modules.presentation.views.text_picture_brush import (
    text_gradient_brush,
    text_outline_pen,
)
from atboffice.vfs import etree as ET
from tests.presentation.pptx_r9_helpers import NS, add_textbox, edited, fixture, load, part, save

DECK = "tdf139618_ImportWordArtGradient"
RED_TO_BLUE = [[0.0, "#FF0000"], [1.0, "#0000FF"]]


def _markup(root: ET.Element, name: str) -> list[bytes]:
    found = root.findall(f".//p:sp/p:txBody/a:p/a:r/a:rPr/a:{name}", NS)
    return [ET.tostring(el, method="c14n", exclusive=True, with_tail=False) for el in found]


def _painted(grad: dict[str, Any], width: int = 100, height: int = 50) -> QImage:
    image = QImage(width, height, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    box = QRectF(0, 0, width, height)
    painter = QPainter(image)
    painter.fillRect(box, text_gradient_brush(grad, QColor, box))
    painter.end()
    return image


@pytest.mark.parametrize("name", ["ln", "gradFill"])
def test_fills_and_outlines_are_saved_as_they_were(qapp: Any, name: str) -> None:
    before, after, _data = edited(DECK)
    assert len(_markup(before, name)) == 6
    assert _markup(after, name) == _markup(before, name)


def test_text_that_was_edited_keeps_them(qapp: Any) -> None:
    pres = load(DECK)
    for shape in pres.slides[0].shapes:
        editor = ShapeTextEditorItem(ShapeGraphicsItem(shape))
        shape.text = editor.to_text_body()
    add_textbox(pres)
    after = part(save(pres))
    for name in ("ln", "gradFill"):
        assert _markup(after, name) == _markup(part(fixture(DECK)), name)


def test_runs_survive_a_copy(qapp: Any) -> None:
    for shape in load(DECK).slides[0].shapes:
        for para in shape.text.paragraphs:
            for run in para.runs:
                copied = TextRun.from_dict(run.to_dict())
                assert (copied.grad, copied.outline) == (run.grad, run.outline)


def test_another_fill_drops_the_kept_markup(qapp: Any) -> None:
    pres = load(DECK)
    run = pres.slides[0].shapes[1].text.paragraphs[0].runs[0]
    run.color, run.grad = "#123456", None
    props = part(save(pres)).findall(".//p:sp", NS)[1].find(".//a:r/a:rPr", NS)
    assert props.find("a:gradFill", NS) is None
    assert props.find("a:solidFill/a:srgbClr", NS).get("val") == "123456"


def test_plain_gradients_stay_as_they_were() -> None:
    run = load(DECK).slides[0].shapes[0].text.paragraphs[0].runs[0]
    assert run.grad == {"stops": [[0.0, "#FFC000"], [1.0, "#C00000"]], "ang": 21.0}
    brush = text_gradient_brush(run.grad, QColor)
    assert brush.gradient().type() == QGradient.Type.LinearGradient


def test_bad_details_are_left_out() -> None:
    grad = {"stops": RED_TO_BLUE, "ang": 0.0}
    bad = {"alphas": [0.5], "path": "circle", "focus": ["x"] * 4, "xml": "<a:gradFill"}
    assert TextRun.from_dict({"t": "x", "grad": {**grad, **bad}}).grad == grad
    outline = {"w": 0.0, "color": "#FF0000"}
    assert outline_from_dict({**outline, "cap": '"', "dash": "?", "alpha": "x"}) == outline
    assert outline_from_dict({"w": 1.0}) is None


def test_a_circle_is_round_and_centred(qapp: Any) -> None:
    grad = {"stops": RED_TO_BLUE, "path": "circle", "focus": [0.5] * 4, "tile": [0.0] * 4}
    image = _painted(grad)
    assert image.pixelColor(50, 25).red() > 245
    assert image.pixelColor(0, 0).blue() > 245
    across, down = image.pixelColor(70, 25), image.pixelColor(50, 45)
    assert abs(across.red() - down.red()) <= 8


def test_a_rectangle_fades_from_its_corner(qapp: Any) -> None:
    """The deck's third text: clear at the top right, full at the left and at the bottom."""
    grad = {
        "stops": [[0.0, "#0000FF"], [1.0, "#0000FF"]],
        "alphas": [0.0, 1.0],
        "path": "rect",
        "focus": [1.0, 0.0, 0.0, 1.0],
        "tile": [0.0, -1.0, -1.0, 0.0],
    }
    image = _painted(grad)
    assert image.pixelColor(98, 1).alpha() < 15
    for x, y in ((1, 1), (1, 48), (98, 48)):
        assert image.pixelColor(x, y).alpha() > 235, (x, y)
    assert image.pixelColor(50, 1).alpha() == pytest.approx(128, abs=8)
    assert image.pixelColor(50, 24).alpha() == pytest.approx(128, abs=8)


def test_outline_pens() -> None:
    pen = text_outline_pen({"color": "#00FF00", "alpha": 0.4}, QColor, 6.0)
    assert pen.color().alphaF() == pytest.approx(0.4, abs=0.01)
    assert pen.style() == Qt.PenStyle.SolidLine and pen.joinStyle() == Qt.PenJoinStyle.RoundJoin
    dots = {"color": "#00FF00", "cap": "rnd", "dash": "sysDot", "join": "bevel"}
    pen = text_outline_pen(dots, QColor, 1.75)
    assert pen.capStyle() == Qt.PenCapStyle.RoundCap
    assert pen.joinStyle() == Qt.PenJoinStyle.BevelJoin
    assert pen.dashPattern() == pytest.approx([0.01, 2.0])


def test_no_outline_is_not_drawn(qapp: Any) -> None:
    shape = load(DECK).slides[0].shapes[2]
    run = shape.text.paragraphs[0].runs[0]
    assert run.outline == {"w": 6.0, "none": True, "dash": "solid"}
    assert drawn_outline(run) is None
    editor = ShapeTextEditorItem(ShapeGraphicsItem(shape))
    fmt = editor.document().begin().begin().fragment().charFormat()
    assert fmt.textOutline().style() == Qt.PenStyle.NoPen


def test_the_slide_shows_all_three(qapp: Any) -> None:
    pres = load(DECK)
    image = render_slide_high_fidelity(pres.slides[0], pres, 960, round(960 * pres.h / pres.w))
    k = 960 / pres.w
    colors = []
    for shape in pres.slides[0].shapes:
        xs = range(round(shape.x * k), round((shape.x + shape.w) * k))
        ys = range(round(shape.y * k), round((shape.y + shape.h) * k))
        colors.append({image.pixelColor(x, y).name() for x in xs for y in ys})
    opaque_green = "#70ad47"
    assert opaque_green not in colors[0]  # its outline is see-through
    third = [QColor(c) for c in colors[2]]
    assert min(c.red() for c in third) < 80
    assert len(third) > 40  # a fade, not one flat blue
