# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1079: ``curvedConnector4`` and ``curvedConnector5`` are curves, not boxes."""

from __future__ import annotations

import pytest
from PySide6.QtGui import QPainterPath

from atboffice.drawing.preset_geometries import OPEN_GEOMETRIES, create_preset_path
from atboffice.modules.presentation.models.shape import Line, Shape
from atboffice.modules.presentation.views.shape_item import ShapeGraphicsItem
from atboffice.modules.presentation.views.slide_canvas import SlideScene
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from tests.presentation.pptx_r9_helpers import NS, edited, load

DECK = "curvedConnectors"
ADJ = {"adj1": -31551.0, "adj2": 326191.0, "adj3": 127356.0}
W, H = 200.0, 100.0


def _points(path: QPainterPath) -> list[tuple[float, float]]:
    return [(path.elementAt(i).x, path.elementAt(i).y) for i in range(path.elementCount())]


def _is_smooth(path: QPainterPath) -> bool:
    """True when the control points on both sides of each joint lie on one line with it."""
    pts = _points(path)
    for i in range(3, len(pts) - 1, 3):
        (ax, ay), (bx, by), (cx, cy) = pts[i - 1 : i + 2]
        if abs((bx - ax) * (cy - by) - (by - ay) * (cx - bx)) > 1e-6:
            return False
    return True


@pytest.mark.parametrize("adj", [{}, ADJ])
@pytest.mark.parametrize(("geom", "curves"), [("curvedConnector4", 3), ("curvedConnector5", 4)])
def test_the_curve_runs_from_corner_to_corner(geom, curves, adj) -> None:
    path = create_preset_path(geom, W, H, adj)
    pts = _points(path)
    assert len(pts) == 1 + 3 * curves
    assert pts[0] == (0.0, 0.0) and pts[-1] == (W, H)
    assert _is_smooth(path)
    # It leaves level; 4 arrives going straight down or up, 5 arrives level.
    assert pts[1][1] == 0.0
    assert (pts[-2][0] == W) if geom == "curvedConnector4" else (pts[-2][1] == H)


def test_the_joints_follow_the_guides() -> None:
    four = _points(create_preset_path("curvedConnector4", W, H, {"adj1": 25000, "adj2": -50000}))
    assert (four[3], four[6]) == ((50.0, -25.0), (125.0, -50.0))
    five = _points(create_preset_path("curvedConnector5", W, H, ADJ))
    x3, y4, x6 = W * -0.31551, H * 3.26191, W * 1.27356  # not clamped to the box
    assert five[3] == pytest.approx((x3, y4 / 2))
    assert five[6] == pytest.approx(((x3 + x6) / 2, y4))
    assert five[9] == pytest.approx((x6, (H + y4) / 2))


@pytest.mark.parametrize("geom", ["curvedConnector4", "curvedConnector5"])
def test_they_are_connectors_without_a_fill(geom) -> None:
    assert geom in OPEN_GEOMETRIES
    assert Shape(id="c", geom=geom).is_connector


def test_the_deck_is_drawn_as_powerpoint_draws_it(qapp) -> None:
    pres = load(DECK)
    image = render_slide_high_fidelity(pres.slides[0], pres, 1000, round(1000 * pres.h / pres.w))

    def blue(x: float, y: float) -> bool:
        """The connector's colour near a point given in thousandths of the slide width."""
        return any(
            image.pixelColor(int(x) + dx, int(y) + dy).hue() in range(190, 215)
            and image.pixelColor(int(x) + dx, int(y) + dy).saturation() > 80
            for dx in range(-4, 5)
            for dy in range(-4, 5)
        )

    # On the curve: over the upper box, far right, under the lower box.
    assert blue(248, 79) and blue(373, 256) and blue(287, 431)
    # The arrowhead points up at the bottom of the lower box: wider further down.
    rows = [sum(blue_at(image, x, y) for x in range(180, 220)) for y in (374, 378)]
    assert 0 < rows[0] < rows[1]
    # Where the box drawn before had its sides.
    assert not blue(123, 300) and not blue(200, 200)


def blue_at(image, x: int, y: int) -> bool:
    color = image.pixelColor(x, y)
    return color.saturation() > 80 and color.hue() in range(190, 215)


@pytest.mark.parametrize("flip_h", [False, True])
@pytest.mark.parametrize("flip_v", [False, True])
def test_the_arrowhead_follows_the_end_of_the_curve(qapp, flip_h, flip_v) -> None:
    pres = load(DECK)
    line = Line(color="#0070C0", width=2.0, tail={"type": "triangle", "w": "lg", "len": "lg"})
    shape = Shape(id="c", type="line", geom="curvedConnector4", x=300, y=200, w=200, h=100)
    shape.line, shape.flip_h, shape.flip_v = line, flip_h, flip_v
    pres.slides[0].shapes[:] = [shape]
    image = render_slide_high_fidelity(pres.slides[0], pres, round(pres.w), round(pres.h))
    end_x, end_y = 300 if flip_h else 500, 200 if flip_v else 300
    back = 1 if flip_v else -1  # the curve arrives vertically
    near, far = (
        sum(blue_at(image, x, end_y + back * d) for x in range(end_x - 15, end_x + 16))
        for d in (3, 7)
    )
    assert 0 < near < far


def test_the_curve_outside_the_box_belongs_to_the_shape(qapp) -> None:
    pres = load(DECK)
    scene = SlideScene(
        slide=pres.slides[0], slide_width=pres.w, slide_height=pres.h, presentation=pres
    )
    shape = next(s for s in pres.slides[0].shapes if s.geom == "curvedConnector5")
    item = scene._items_by_id[shape.id]
    assert isinstance(item, ShapeGraphicsItem)
    curve = create_preset_path(shape.geom, shape.w, shape.h, shape.adj).boundingRect()
    assert item.boundingRect().height() >= curve.height()
    assert item.boundingRect().width() >= curve.width()
    scene.clear()


def test_the_connector_is_saved_with_its_guides() -> None:
    before, after, _data = edited(DECK)
    for slide in (before, after):
        geom = slide.find(".//p:cxnSp/p:spPr/a:prstGeom[@prst='curvedConnector5']", NS)
        guides = {g.get("name"): g.get("fmla") for g in geom.iter(f"{{{NS['a']}}}gd")}
        assert guides == {k: f"val {int(v)}" for k, v in ADJ.items()}
