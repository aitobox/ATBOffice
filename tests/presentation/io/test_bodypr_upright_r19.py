# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1304: text with ``upright="1"`` stays level however its shape is turned."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPointF, QRectF

from atboffice.drawing.preset_geometries.text_rect import preset_text_rect, upright_text_rect
from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.models.text import TextBody
from atboffice.modules.presentation.views.slide_canvas import SlideScene
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from tests.presentation.pptx_r9_helpers import NS, fixture, load, names, part, save

DECK = "tdf149538_upright"


def _callout(pres) -> Shape:
    (shape,) = [s for s in pres.slides[0].shapes if s.geom == "rightArrowCallout"]
    return shape


def _ink(pres) -> QRectF:
    """The box round the black text on a 1280 x 853 picture of the slide."""
    image = render_slide_high_fidelity(pres.slides[0], pres, 1280, 853)
    dark = [
        (x, y)
        for x in range(0, 1280, 2)
        for y in range(853)
        if image.pixelColor(x, y).lightness() < 60 and image.pixelColor(x, y).hslSaturation() < 40
    ]
    xs, ys = [p[0] for p in dark], [p[1] for p in dark]
    return QRectF(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))


def test_the_attribute_is_saved_with_a_changed_shape() -> None:
    pres = load(DECK)
    shape = _callout(pres)
    assert shape.text.upright is True
    shape.x += 1.0
    data = save(pres)
    assert names(fixture(DECK)) <= names(data)
    (body,) = [b for b in part(data).iterfind(".//a:bodyPr", NS) if b.get("upright")] or [None]
    assert body is not None and body.get("upright") == "1"
    assert _callout(read_pptx(data)).text.upright is True
    assert TextBody.from_dict(shape.text.to_dict()).upright is True
    assert "upright" not in TextBody.from_text("x").to_dict()


def test_the_text_lies_level_over_the_box_of_the_callout(qapp) -> None:
    # PowerPoint 2010: eight lines, about 316 x 150, in the middle of the box and not the arrow.
    ink = _ink(load(DECK))
    assert ink.width() == pytest.approx(312, abs=12) and ink.height() == pytest.approx(152, abs=12)
    assert ink.center().x() == pytest.approx(615, abs=8)
    assert ink.center().y() == pytest.approx(508, abs=10)


def test_a_shape_on_its_side_swaps_the_sides_of_the_text() -> None:
    frame = QRectF(10, 20, 100, 40)
    for turn in (0.0, 30.0, 170.0, 180.0, 330.0):
        assert upright_text_rect(frame, turn) == frame
    for turn in (45.0, 90.0, 270.0, -70.6):
        turned = upright_text_rect(frame, turn)
        assert (turned.width(), turned.height()) == (40, 100)
        assert turned.center() == frame.center()


@pytest.mark.parametrize(
    ("geom", "box"),
    [
        ("rightArrowCallout", (0, 0, 60, 50)),
        ("leftArrowCallout", (40, 0, 60, 50)),
        ("downArrowCallout", (0, 0, 100, 30)),
        ("upArrowCallout", (0, 20, 100, 30)),
    ],
)
def test_the_text_of_an_arrow_callout_goes_in_its_box(geom, box) -> None:
    rect = preset_text_rect(geom, 100, 50, adjustments={"adj4": 60000})
    assert rect.getRect() == pytest.approx(box)


def test_the_editor_stands_where_the_text_is_painted(qapp) -> None:
    pres = load(DECK)
    shape = _callout(pres)
    scene = SlideScene(slide=pres.slides[0], presentation=pres)
    item = scene._items_by_id[shape.id]
    editor = item.start_text_editing()
    corner, right = editor.mapToScene(QPointF(0, 0)), editor.mapToScene(QPointF(50, 0))
    assert (right - corner).y() == pytest.approx(0.0, abs=1e-6)  # level on the slide
    scale = pres.w / 1280.0
    assert corner.x() == pytest.approx(457 * scale, abs=6)
    assert corner.y() == pytest.approx(432 * scale, abs=8)
    assert editor.to_text_body().upright is True
    editor.cancel_editing()


def test_plain_text_still_turns_with_its_shape(qapp) -> None:
    pres = load(DECK)
    _callout(pres).text.upright = None
    ink = _ink(pres)
    assert ink.height() > 200  # lines that climb with the shape


def test_text_in_a_turned_member_of_a_group_is_level_too(qapp) -> None:
    pres = load(DECK)
    kid = _callout(pres)
    group = Shape(id="g", type="group", x=kid.x, y=kid.y, w=kid.w, h=kid.h, kids=[kid])
    expected = _ink(pres)
    pres.slides[0].shapes = [group]
    seen = _ink(pres)
    assert seen.getRect() == pytest.approx(expected.getRect(), abs=3)
