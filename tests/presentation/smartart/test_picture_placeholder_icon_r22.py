# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1394: empty places for pictures in a diagram, and a formula wider than its shape."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.presentation.models.shape import Shape, iter_shapes
from atboffice.modules.presentation.smartart.pictures import picture_slots
from atboffice.modules.presentation.tools.arrange import ungroup_shape
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from atboffice.modules.writer.layout.math_wrap import split_display
from atboffice.modules.writer.models.omml import MathRun, OfficeMathItem
from atboffice.vfs import etree as ET
from tests.presentation.pptx_r9_helpers import add_textbox, fixture, load, names, save
from tests.presentation.views.edit_mode_helpers import scene_of

HEXAGONS, CARDS = "__tdf131553", "smartart-rotation2"
DGM = "http://schemas.openxmlformats.org/drawingml/2006/diagram"


def _slots(pres) -> list[Shape]:
    return [s for s in iter_shapes(pres.slides[0].shapes) if s.picture_slot]


def _edit_view(pres, zoom: float = 1.0) -> QImage:
    image = QImage(round(pres.w * zoom), round(pres.h * zoom), QImage.Format.Format_ARGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    scene = scene_of(pres)
    scene.render(painter, QRectF(image.rect()), QRectF(0, 0, pres.w, pres.h))
    painter.end()
    return image


def _icon_width(image: QImage, slot: Shape, zoom: float) -> int:
    """How many pixels in the middle row of a slot differ from its own colour."""
    y = round((slot.y + slot.h / 2) * zoom)
    middle = round((slot.x + slot.w / 2) * zoom)
    plain = image.pixelColor(round((slot.x + slot.w * 0.25) * zoom), y)
    return sum(image.pixelColor(x, y) != plain for x in range(middle - 30, middle + 30))


@pytest.mark.parametrize(("deck", "count"), [(HEXAGONS, 1), (CARDS, 3)])
def test_empty_places_have_an_icon_of_one_size_while_editing(qapp, deck, count) -> None:
    pres = load(deck)
    slots = _slots(pres)
    assert len(slots) == count
    for zoom in (1.0, 2.0):
        image = _edit_view(pres, zoom)
        for slot in slots:
            assert 14 <= _icon_width(image, slot, zoom) <= 21


def test_shows_and_print_have_no_icon(qapp) -> None:
    pres = load(CARDS)
    image = render_slide_high_fidelity(pres.slides[0], pres, round(pres.w), round(pres.h))
    assert all(_icon_width(image, slot, 1.0) == 0 for slot in _slots(pres))


def test_the_shapes_of_an_ungrouped_diagram_have_no_icon(qapp) -> None:
    pres = load(CARDS)
    slide = pres.slides[0]
    (diagram,) = [s for s in slide.shapes if s.sa]
    slots = _slots(pres)
    ungroup_shape(slide, diagram)
    assert all(_icon_width(_edit_view(pres), slot, 1.0) == 0 for slot in slots)


def test_a_place_is_kept_by_copies_and_the_layout_engine(qapp) -> None:
    slot = _slots(load(CARDS))[0]
    assert Shape.from_dict(slot.to_dict()).picture_slot
    assert "picture_slot" not in Shape(id="a").to_dict()
    assert _slots(load("smartart-missing-bullet"))  # a file without a drawing of its diagram
    assert not _slots(load("smartart-picture-strip"))  # all its places are taken


def test_only_nodes_with_a_placeholder_picture_are_places() -> None:
    layout = ET.fromstring(
        f'<layoutDef xmlns="{DGM}"><layoutNode name="outer"><shape/><layoutNode name="inner">'
        '<choose><if><shape blipPhldr="1"/></if></choose></layoutNode></layoutNode></layoutDef>'
    )
    data = ET.fromstring(
        f'<dataModel xmlns="{DGM}"><ptLst>'
        '<pt modelId="1" type="pres"><prSet presName="outer"/></pt>'
        '<pt modelId="2" type="pres"><prSet presName="inner"/></pt>'
        '<pt modelId="3"><prSet presName="inner"/></pt></ptLst></dataModel>'
    )
    assert picture_slots(data, layout) == {"2"}
    assert picture_slots(None, layout) == picture_slots(data, None) == set()


@pytest.mark.parametrize("deck", [HEXAGONS, CARDS])
def test_an_edit_elsewhere_keeps_all_parts(qapp, deck) -> None:
    pres = load(deck)
    add_textbox(pres)
    assert names(fixture(deck)) <= names(save(pres))


def _formula(*texts: str) -> OfficeMathItem:
    return OfficeMathItem([MathRun(text=t) for t in texts], display=True, font_size=60.0)


def _lines(item: OfficeMathItem, room: float) -> list[str]:
    return [line.plain_text() for line in split_display(item, room, 60.0)]


def test_a_displayed_formula_breaks_before_an_operator(qapp) -> None:
    item = _formula("A", "=", "bcd")
    (whole,) = split_display(item, 1000.0, 60.0)
    assert whole is item
    first, second = split_display(item, whole.width - 5.0, 60.0)
    assert (first.plain_text(), second.plain_text()) == ("A", "=bcd")
    assert first.plain_text() + second.plain_text() == item.plain_text()  # which is unchanged
    assert min(op.x for op in second.layout_box.render_ops) == pytest.approx(0.0)
    assert _lines(_formula("a=b+c"), 1.0) == ["a", "=b", "+c"]
    assert _lines(_formula("abcdef"), 1.0) == ["abcdef"]  # nowhere to break
    assert _lines(_formula("-", "a"), 1.0) == ["-a"]  # a sign, not an operator


def test_the_formula_in_the_hexagon_has_two_lines(qapp) -> None:
    pres = load(HEXAGONS)
    formulas = {
        s.id: (s, run)
        for s in iter_shapes(pres.slides[0].shapes)
        if s.text
        for p in s.text.paragraphs
        for run in p.runs
        if run.math is not None
    }
    ((shape, run),) = formulas.values()
    run.size = 72.0  # too wide for one line, whichever font stands in for Cambria Math
    zoom = 2.0
    image = _edit_view(pres, zoom)
    left, middle = shape.x + shape.w * 0.17, shape.x + shape.w * 0.3

    def ink(top: float, bottom: float) -> int:
        return sum(
            image.pixelColor(x, y).lightness() > 200
            for x in range(round(left * zoom), round(middle * zoom))
            for y in range(
                round((shape.y + shape.h * top) * zoom), round((shape.y + shape.h * bottom) * zoom)
            )
        )

    assert ink(0.2, 0.47) > 50 and ink(0.55, 0.8) > 50  # "A" above "="
