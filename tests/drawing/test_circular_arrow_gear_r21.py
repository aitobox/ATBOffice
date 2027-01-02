# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1361: round arrows follow their adjust values, gears are solid, and their text is level."""

from __future__ import annotations

import math

import pytest
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QImage, QPainter

from atboffice.drawing.diagram_text import is_turned_level
from atboffice.drawing.preset_geometries import create_preset_path
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.models.text import Paragraph, TextBody, TextRun
from atboffice.modules.presentation.views.shape_item import ShapeGraphicsItem
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from atboffice.modules.presentation.views.text_editor import ShapeTextEditorItem
from tests.presentation.pptx_r9_helpers import add_textbox, fixture, load, names, save

DECK = "tdf149551_SmartArt_Gear"
SIDE = 200.0
# The arrows of the deck: by gears One, Two and Three.
ONE = {"adj1": 4687, "adj2": 299029, "adj3": 2500236, "adj4": 15896029, "adj5": 5469}
TWO = {"adj1": 6452, "adj2": 429999, "adj3": 10489124, "adj4": 14837806, "adj5": 7527}


def _on_ring(geom: str, adj: dict[str, float], degrees: float) -> bool:
    """Whether the middle of the ring is filled at ``degrees``, clockwise from the right."""
    path = create_preset_path(geom, SIDE, SIDE, adj)
    radius = SIDE * (0.5 - adj.get("adj5", 12500) / 100000.0)
    angle = math.radians(degrees)
    middle = SIDE / 2.0
    return path.contains(
        QPointF(middle + radius * math.cos(angle), middle + radius * math.sin(angle))
    )


@pytest.mark.parametrize(
    ("geom", "adj", "on", "off"),
    [
        ("circularArrow", ONE, (267, 300, 0, 40), (50, 90, 180, 260)),
        ("leftCircularArrow", TWO, (245, 210, 178), (250, 300, 0, 90, 160)),
        ("circularArrow", {}, (185, 270, 340), (10, 90, 175)),  # over the top
        ("leftCircularArrow", {}, (175, 90, 20), (350, 270, 185)),  # below
    ],
)
def test_the_ring_runs_between_its_angles(geom, adj, on, off) -> None:
    assert all(_on_ring(geom, adj, degrees) for degrees in on)
    assert not any(_on_ring(geom, adj, degrees) for degrees in off)


def test_the_left_arrow_takes_either_sign_for_its_head() -> None:
    plus = create_preset_path("leftCircularArrow", SIDE, SIDE, TWO)
    minus = create_preset_path("leftCircularArrow", SIDE, SIDE, {**TWO, "adj2": -429999})
    assert plus == minus


@pytest.mark.parametrize("geom", ["circularArrow", "leftCircularArrow"])
@pytest.mark.parametrize("size", [(1.0, 1.0), (300.0, 20.0), (20.0, 300.0)])
@pytest.mark.parametrize("value", [-1e9, 0, 50000, 1e9, math.nan])
def test_odd_adjust_values_give_a_finite_path(geom, size, value) -> None:
    path = create_preset_path(geom, *size, {f"adj{i}": value for i in range(1, 6)})
    box = path.boundingRect()
    assert all(math.isfinite(v) for v in (box.x(), box.y(), box.width(), box.height()))
    assert box.width() <= 2 * max(size) and box.height() <= 2 * max(size)


@pytest.mark.parametrize(("geom", "teeth"), [("gear6", 6), ("gear9", 9)])
def test_gears_are_solid_with_a_tooth_on_top(geom: str, teeth: int) -> None:
    path = create_preset_path(geom, SIDE, SIDE)
    assert path.contains(QPointF(SIDE / 2, SIDE / 2))
    assert path.boundingRect().top() == pytest.approx(
        0.0, abs=2.5
    )  # the foot of a tooth is a chord
    radius = SIDE * 0.46
    inside = [
        path.contains(
            QPointF(
                SIDE / 2 + radius * math.sin(math.radians(a)),
                SIDE / 2 - radius * math.cos(math.radians(a)),
            )
        )
        for a in range(360)
    ]
    assert inside[0]
    assert sum(inside[i] and not inside[i - 1] for i in range(360)) == teeth


def test_only_text_turned_back_by_the_turn_of_its_shape_is_level() -> None:
    assert is_turned_level(345.0, -345.0)
    assert is_turned_level(345.0, 15.0)
    assert not is_turned_level(345.0, 0.0)
    assert not is_turned_level(90.0, 270.0)  # a text direction
    assert not is_turned_level(180.0, 180.0)
    assert not is_turned_level(0.0, 0.0)


def test_the_text_of_the_turned_gear_is_level_and_in_the_middle(qapp) -> None:
    (frame,) = load(DECK).slides[0].shapes
    gears = {kid.text.plain_text: kid for kid in frame.kids if kid.geom.startswith("gear")}
    assert gears["Three"].rot == pytest.approx(345.0)
    assert gears["Three"].text.upright
    assert not gears["One"].text.upright and not gears["Two"].text.upright
    left, top, right, bottom = gears["Three"].text.insets
    assert left == pytest.approx(right, abs=0.1) and top == pytest.approx(bottom, abs=0.1)
    assert gears["Three"].w - left - right == pytest.approx(792000 / 12700, abs=0.1)


def test_the_slide_looks_as_in_powerpoint(qapp) -> None:
    pres = load(DECK)
    image = render_slide_high_fidelity(pres.slides[0], pres, 1320, 990)
    grey = 170

    def shade(x: int, y: int) -> int:
        return image.pixelColor(x, y).lightness()

    # On the arrows by One, Two and Three, and where the box of the second used to be.
    for x, y in ((644, 400), (110, 250), (222, 110)):
        assert shade(x, y) == pytest.approx(grey, abs=6)
    assert shade(180, 245) == shade(290, 330) == 255

    def middle(cols: range, rows: range) -> float:
        ink = [x for x in cols for y in rows if shade(x, y) < 100]
        return (min(ink) + max(ink)) / 2

    assert middle(range(350, 560), range(365, 425)) == pytest.approx(454, abs=5)
    assert middle(range(170, 305), range(262, 310)) == pytest.approx(237, abs=5)


def test_saving_keeps_the_diagram(qapp) -> None:
    pres = load(DECK)
    add_textbox(pres)
    assert names(fixture(DECK)) <= names(save(pres))


def _left_text(anchor_ctr: bool) -> TextBody:
    run = TextRun(text="HH", size=20.0, color="#000000", font="Arial")
    return TextBody(
        insets=(0.0,) * 4,
        anchor_ctr=anchor_ctr,
        paragraphs=[Paragraph(level=0, props={"algn": "l"}, runs=[run])],
    )


def test_anchor_ctr_centres_level_text_and_its_editor(qapp) -> None:
    def ink(body: TextBody) -> tuple[int, int]:
        image = QImage(200, 60, QImage.Format.Format_RGB32)
        image.fill(Qt.GlobalColor.white)
        painter = QPainter(image)
        ShapeTextEditorItem.render_static_text(painter, body, QRectF(0, 0, 200, 60))
        painter.end()
        dark = [x for x in range(200) for y in range(60) if image.pixelColor(x, y).lightness() < 99]
        return min(dark), max(dark)

    assert ink(_left_text(False))[0] < 5
    first, last = ink(_left_text(True))
    assert (first + last) / 2 == pytest.approx(100, abs=2)

    shape = Shape(id="s", type="text", x=0, y=0, w=200, h=60, text=_left_text(True))
    assert ShapeTextEditorItem(ShapeGraphicsItem(shape)).pos().x() == pytest.approx(first, abs=4)
