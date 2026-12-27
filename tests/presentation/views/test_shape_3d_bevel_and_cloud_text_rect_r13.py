# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1147: lit bevel rims of shapes, and text that stays inside a cloud."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath

from atboffice.drawing.preset_geometries import create_preset_path
from atboffice.drawing.preset_geometries.text_rect import preset_text_rect
from atboffice.drawing.scene3d_bevel import paint_bevel
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.models.text import TextBody
from atboffice.modules.presentation.views.shape_item import ShapeGraphicsItem
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from atboffice.modules.presentation.views.text_editor import ShapeTextEditorItem
from tests.presentation.pptx_r9_helpers import NS, edited, load

BEVEL = "AutoShapes_3D_Bevel_Shadow"
REFLECTION = "AutoShapes_2D_Reflection_full"
FILL = QColor(79, 129, 189)
CIRCLE = {"light_dir": "t", "bevel_t": {"w": 10.0, "h": 10.0, "prst": "circle"}}


def _square(hole: bool = False) -> QPainterPath:
    path = QPainterPath()
    path.addRect(20, 20, 160, 160)
    if hole:
        path.addRect(70, 70, 60, 60)
    return path


def _painted(path: QPainterPath, scene, fill: QColor | None = FILL, **line) -> QImage:
    image = QImage(200, 200, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(QColor("white"))
    painter = QPainter(image)
    painter.fillPath(path, FILL)
    paint_bevel(painter, path, scene, fill, **line)
    painter.end()
    return image


def _levels(image: QImage) -> dict[str, int]:
    """The green of each side two points inside the edge, and of the middle."""
    spots = {"t": (100, 22), "b": (100, 177), "l": (22, 100), "r": (177, 100), "m": (100, 100)}
    return {name: image.pixelColor(*spot).green() for name, spot in spots.items()}


def test_rims_are_lit_as_in_powerpoint(qapp) -> None:
    pres = load(BEVEL)
    image = render_slide_high_fidelity(pres.slides[0], pres, 1420, 1065)
    # Rows of the picture in #1147, at the same scale: distance from the edge -> its colour.
    shape = pres.slides[0].shapes[1]
    k = 1420 / pres.w
    x, top, bottom = (shape.x + shape.w / 2) * k, shape.y * k, (shape.y + shape.h) * k
    middle = image.pixelColor(int(x), int((top + bottom) / 2))
    assert (middle.red(), middle.green(), middle.blue()) == pytest.approx((87, 139, 201), abs=3)
    greens = {d: image.pixelColor(int(x), round(top + d)).green() for d in (-1, 4, 6)}
    assert greens[-1] < 115 and greens[4] > 170 and greens[6] > 165
    assert image.pixelColor(int(x), round(bottom - 2)).green() < 110
    left = image.pixelColor(round(shape.x * k) + 1, int((top + bottom) / 2)).green()
    right = image.pixelColor(round((shape.x + shape.w) * k) - 2, int((top + bottom) / 2)).green()
    assert right < left < 125


@pytest.mark.parametrize(("direction", "bright"), [("t", "t"), ("b", "b"), ("l", "l"), ("r", "r")])
def test_the_side_towards_the_light_is_the_brightest(qapp, direction, bright) -> None:
    levels = _levels(_painted(_square(), {**CIRCLE, "light_dir": direction}))
    assert max("tblr", key=lambda side: levels[side]) == bright


def test_the_inside_of_a_hole_faces_the_other_way(qapp) -> None:
    image = _painted(_square(hole=True), CIRCLE)
    above, below = image.pixelColor(100, 67).green(), image.pixelColor(100, 132).green()
    assert below > above
    assert image.pixelColor(100, 100) == QColor("white")


@pytest.mark.parametrize("prst", ["circle", "angle", "relaxedInset", "softRound", "unheard"])
def test_nothing_is_painted_outside_the_shape(qapp, prst) -> None:
    star = create_preset_path("star32", 160, 160).translated(20, 20)
    scene = {"light_dir": "t", "bevel_t": {"w": 30.0, "h": 5.0, "prst": prst}}
    image = _painted(star, scene)
    assert star.contains(QPointF(100, 100)) and image.pixelColor(100, 100) != QColor("white")
    for x, y in ((21, 21), (178, 178), (40, 30), (190, 100)):
        assert image.pixelColor(x, y) == QColor("white")


def test_gradients_show_through(qapp) -> None:
    image = _painted(_square(), CIRCLE, fill=None)
    levels = _levels(image)
    assert image.pixelColor(100, 26).green() > levels["m"] > levels["b"]
    assert levels["m"] == pytest.approx(139, abs=2)


def test_the_line_keeps_its_colour_in_the_bevel(qapp) -> None:
    image = _painted(_square(), CIRCLE, line=QColor("#aa0000"), line_width=4.0)
    assert image.pixelColor(100, 19).green() < 10 < image.pixelColor(100, 25).green()


@pytest.mark.parametrize(
    "scene",
    [
        None,
        {},
        {"bevel_t": None},
        {"bevel_t": {"w": 0.0, "h": 6.0}},
        {"bevel_t": {"w": 6.0, "h": 0}},
    ],
)
def test_without_a_bevel_nothing_changes(qapp, scene) -> None:
    assert set(_levels(_painted(_square(), scene)).values()) == {129}


def test_a_shape_without_a_fill_or_with_an_open_outline_is_left_alone(qapp) -> None:
    line = QPainterPath(QPointF(20, 20))
    line.lineTo(180, 180)
    image = QImage(200, 200, QImage.Format.Format_ARGB32_Premultiplied)
    painter = QPainter(image)
    assert paint_bevel(painter, line, CIRCLE, FILL) is False
    assert paint_bevel(painter, QPainterPath(), CIRCLE, FILL) is False
    painter.end()


@pytest.mark.parametrize("deck", [BEVEL, REFLECTION])
def test_the_text_wraps_inside_the_cloud(qapp, deck) -> None:
    pres = load(deck)
    cloud = next(s for s in pres.slides[0].shapes if s.geom == "cloudCallout")
    outline = create_preset_path("cloudCallout", cloud.w, cloud.h, cloud.adj)
    image = render_slide_high_fidelity(pres.slides[0], pres, 2160, 1620)
    k = 2160 / pres.w
    white = [
        (x / 2, y / 2)
        for y in range(int(cloud.h * 1.7))
        for x in range(int(cloud.w * 2))
        if outline.contains(QPointF(x / 2, y / 2))
        and image.pixelColor(int((cloud.x + x / 2) * k), int((cloud.y + y / 2) * k)).red() > 235
    ]
    rows = sorted({y for _x, y in white})
    lines = 1 + sum(b - a > 1.0 for a, b in zip(rows, rows[1:]))
    assert lines == 2
    # Clear of the outline, and centred where the preset puts its text.
    for x, y in white:
        assert outline.contains(QRectF(x - 3, y - 3, 6, 6))
    middle = (min(x for x, _y in white) + max(x for x, _y in white)) / 2
    assert middle == pytest.approx(cloud.w * (2977 + 17087) / 43200, abs=2)


def test_the_cloud_fills_its_box() -> None:
    box = create_preset_path("cloud", 200, 100).boundingRect()
    assert (box.left(), box.top()) == pytest.approx((0, 0), abs=1.5)
    assert (box.right(), box.bottom()) == pytest.approx((200, 100), abs=1.5)


@pytest.mark.parametrize("adj", [{}, {"adj1": 0, "adj2": 0}, {"adj1": -90000, "adj2": -90000}])
def test_a_bubble_stands_at_the_tip(adj) -> None:
    path = create_preset_path("cloudCallout", 200, 100, adj)
    tip = QPointF(
        200 * (0.5 + adj.get("adj1", -20833) / 1e5), 100 * (0.5 + adj.get("adj2", 62500) / 1e5)
    )
    assert path.contains(tip)


def test_the_text_area_turns_over_with_the_shape() -> None:
    plain, turned = (preset_text_rect("cloud", 216, 216, f, f) for f in (False, True))
    assert plain.left() == pytest.approx(29.77) and plain.bottom() == pytest.approx(173.37)
    assert turned.right() == pytest.approx(216 - 29.77)
    assert turned.top() == pytest.approx(216 - 173.37)
    for geom in ("rect", "ellipse", None):
        assert preset_text_rect(geom, 50, 20) == QRectF(0, 0, 50, 20)


def test_typing_happens_where_the_text_is_shown(qapp) -> None:
    text = TextBody.from_text("Want cheese?")
    shape = Shape(id="c", type="shape", geom="cloudCallout", w=216, h=108, text=text)
    editor = ShapeTextEditorItem(ShapeGraphicsItem(shape))
    left, top, right, _bottom = text.insets
    area = preset_text_rect("cloudCallout", 216, 108)
    assert editor.pos().x() == pytest.approx(area.x() + left)
    assert editor.pos().y() == pytest.approx(area.y() + top)
    assert editor.textWidth() == pytest.approx(area.width() - left - right)


def test_a_cloud_grows_until_its_text_area_holds_the_text(qapp) -> None:
    text = TextBody.from_text("One line of text\nand another\nand a third")
    text.autofit, text.wrap = "shape", False
    shape = Shape(id="c", type="shape", geom="cloud", w=20, h=20, text=text)
    editor = ShapeTextEditorItem(ShapeGraphicsItem(shape))
    editor.apply_autofit()
    area = preset_text_rect("cloud", shape.w, shape.h)
    _left, top, _right, bottom = text.insets
    assert area.height() - top - bottom >= editor.document().size().height() - 0.5


@pytest.mark.parametrize("deck", [BEVEL, REFLECTION])
def test_the_markup_survives_saving(deck) -> None:
    before, after, _data = edited(deck)
    for name in ("bevelT", "scene3d", "reflection", "outerShdw"):
        assert len(before.findall(f".//a:{name}", NS)) == len(after.findall(f".//a:{name}", NS))
