# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1281: a Radial Venn is drawn as circles that overlap, without connectors."""

from __future__ import annotations

import io
import math

import pytest

from atboffice.drawing.diagram_layouts import overlapping_radial_parts
from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.io.pptx_shape_parser import _normalize_smartart_layout
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.smartart.engine import SmartArtEngine, relayout
from atboffice.modules.presentation.smartart.layouts import get_layout
from tests.presentation.pptx_r9_helpers import edited, load, save

DECK = "smartart-center-cycle"


def _diagram(pres=None) -> Shape:
    (shape,) = [s for s in (pres or load(DECK)).slides[0].shapes if s.sa]
    return shape


def test_the_circles_overlap_the_middle_one() -> None:
    diagram = _diagram()
    assert [k.sa["role"] for k in diagram.kids] == ["node"] * 4
    assert [k.text.plain_text for k in diagram.kids] == ["center", "a", "b", "c"]
    middle, *around = diagram.kids
    for kid in around:
        assert kid.geom == "ellipse" and kid.w == pytest.approx(middle.w / 2.0)
        way = math.hypot(
            kid.x + kid.w / 2 - middle.x - middle.w / 2, kid.y + kid.h / 2 - middle.y - middle.h / 2
        )
        assert way == pytest.approx(0.65 * middle.w)
    assert around[0].y == min(k.y for k in diagram.kids)
    assert around[1].x > middle.x > around[2].x


def test_the_circles_are_see_through_with_a_white_edge_and_dark_text() -> None:
    for kid in _diagram().kids:
        assert kid.fill.color == "#4F81BD" and kid.fill.alpha == pytest.approx(0.5)
        assert kid.line.color == "#FFFFFF" and kid.line.width == 2.0
        assert kid.text.paragraphs[0].runs[0].color == "#000000"


@pytest.mark.parametrize("around", [0, 1, 2, 5, 8, 14])
def test_the_circles_fill_a_square_in_the_frame(around: int) -> None:
    parts = overlapping_radial_parts(around, 400.0, 300.0)
    assert len(parts) == around + 1
    x0, y0 = min(p.x for p in parts), min(p.y for p in parts)
    x1, y1 = max(p.x + p.w for p in parts), max(p.y + p.h for p in parts)
    assert max(x1 - x0, y1 - y0) == pytest.approx(300.0)
    assert (x0 + x1, y0 + y1) == pytest.approx((400.0, 300.0))
    for a, b in zip(parts[1:], parts[2:]):
        assert math.hypot(a.x - b.x, a.y - b.y) >= 0.8 * a.w - 1e-6


def test_only_radial3_has_the_new_layout() -> None:
    assert _normalize_smartart_layout("radial3", get_layout) == "radial3"
    assert _normalize_smartart_layout("radial1", get_layout) == "radial"
    assert _normalize_smartart_layout("radial2", get_layout) == "radial"
    box = {"x": 0.0, "y": 0.0, "w": 400.0, "h": 300.0}
    items = [{"id": "c", "text": "c", "kids": [{"id": "a", "text": "a"}]}]
    engine = SmartArtEngine()
    assert "conn" in [s["role"] for s in engine.layout("radial", items, box)["shapes"]]
    # An edited diagram has the others beside the first item, not below it.
    flat = [{"id": "c", "text": "c"}, {"id": "a", "text": "a"}]
    assert len(engine.layout("radial3", flat, box)["shapes"]) == 2
    assert engine.layout("radial3", [], box)["shapes"] == []


def test_the_diagram_is_saved_and_can_be_edited() -> None:
    _before, _after, data = edited(DECK)
    assert len(_diagram(read_pptx(io.BytesIO(data))).kids) == 4
    pres = load(DECK)
    diagram = _diagram(pres)
    diagram.sa["items"][0]["text"] = "New"
    relayout(diagram)
    again = _diagram(read_pptx(io.BytesIO(save(pres))))
    assert again.sa["layout"] == "radial3"
    assert [k.text.plain_text for k in again.kids] == ["New", "a", "b", "c"]
