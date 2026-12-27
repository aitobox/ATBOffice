# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1145: ``mathEqual`` and ``mathNotEqual`` follow their adjustments."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPointF

from atboffice.drawing.preset_geometries import create_preset_path
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from tests.presentation.pptx_r9_helpers import NS, edited, load

DECK = "tdf144742_mathEqual_mathNotEqual"
WIDE = {"adj1": 25000, "adj2": 6600000, "adj3": 100000}


def _spans(path, x: float, height: float) -> list[tuple[float, float]]:
    """Where ``path`` is filled along the vertical line at ``x``, to half a point."""
    inside = [path.contains(QPointF(x, y / 2 + 0.25)) for y in range(int(height * 2))]
    edges = [
        y / 2 for y in range(len(inside) + 1) if (inside + [False])[y] != ([False] + inside)[y]
    ]
    return list(zip(edges[::2], edges[1::2]))


@pytest.mark.parametrize(
    ("adj", "expected"),
    [
        ({}, [(20.5, 44.0), (56.0, 79.5)]),
        ({"adj1": 10000, "adj2": 40000}, [(20.0, 30.0), (70.0, 80.0)]),
        ({"adj1": 25000, "adj2": 100000}, [(0.0, 25.0), (75.0, 100.0)]),
        ({"adj1": 99999, "adj2": -5}, [(13.5, 86.5)]),
        ({"adj1": "odd", "adj2": float("nan")}, [(20.5, 44.0), (56.0, 79.5)]),
    ],
)
def test_the_bars_of_the_equal_sign(adj, expected) -> None:
    path = create_preset_path("mathEqual", 200, 100, adj)
    found = _spans(path, 30, 100)
    assert len(found) == len(expected)
    for span, wanted in zip(found, expected):
        assert span == pytest.approx(wanted, abs=0.6)
    box = path.boundingRect()
    assert (box.left(), box.right()) == pytest.approx((26.51, 173.49))


def test_the_stroke_of_the_not_equal_sign() -> None:
    path = create_preset_path("mathNotEqual", 100, 100, WIDE)
    points = [(path.elementAt(i).x, path.elementAt(i).y) for i in range(path.elementCount())]
    # It leans 20 degrees to the right, is as thick as the bars and ends squarely.
    for expected in ((78.389, 8.551), (54.896, 0.0)):
        assert any(p == pytest.approx(expected, abs=0.01) for p in points)
    for x, y in points[:-1]:
        assert any(p == pytest.approx((100 - x, 100 - y)) for p in points)


@pytest.mark.parametrize("angle", [4200000, 5400000, 6600000, 9900000])
@pytest.mark.parametrize("thick", [0, 5000, 23520, 50000])
def test_any_stroke_stays_between_top_and_bottom(angle, thick) -> None:
    path = create_preset_path("mathNotEqual", 120, 80, {"adj1": thick, "adj2": angle})
    box = path.boundingRect()
    assert box.top() >= -0.01 and box.bottom() <= 80.01
    assert path.contains(QPointF(60, 40)) is (thick > 0)
    lean = path.boundingRect().right() - 60
    assert lean == pytest.approx(60 - box.left())


def test_an_upright_stroke_is_not_slanted() -> None:
    path = create_preset_path("mathNotEqual", 100, 100, {"adj1": 10000, "adj2": 5400000})
    assert _spans(path, 50, 100) == [(0.0, 100.0)]
    assert _spans(path, 46, 100) == [(0.0, 100.0)]
    assert len(_spans(path, 44, 100)) == 2


@pytest.mark.parametrize("size", [(0, 0), (0, 10), (10, 0)])
def test_empty_boxes_do_not_fail(size) -> None:
    for geom in ("mathEqual", "mathNotEqual"):
        create_preset_path(geom, *size, WIDE)


def test_the_slide_looks_as_in_powerpoint(qapp) -> None:
    pres = load(DECK)
    image = render_slide_high_fidelity(pres.slides[0], pres, 1246, 830)
    # Places in the picture of #1145, twice as large: bars at both edges and the stroke.
    for x, y, color in (
        (300, 200, "#00b050"),
        (300, 640, "#00b050"),
        (300, 420, "#ffffff"),
        (935, 420, "#ffc000"),
        (780, 200, "#ffc000"),
        (820, 420, "#ffffff"),
        (1082, 160, "#ffffff"),
    ):
        assert image.pixelColor(x, y).name() == color, (x, y)


def test_the_adjustments_survive_saving() -> None:
    before, after, _data = edited(DECK)
    for xml in (before, after):
        guides = [(g.get("name"), g.get("fmla")) for g in xml.iterfind(".//a:avLst/a:gd", NS)]
        assert ("adj2", "val 6600000") in guides and len(guides) == 5
