# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1146: the outer shadow of a table (``a:tblPr`` with ``a:effectLst``)."""

from __future__ import annotations

import io

import pytest
from PySide6.QtCore import QPointF, QRectF

from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.views.shape_item import ShapeGraphicsItem
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from atboffice.modules.presentation.views.table_shadow import table_silhouette
from atboffice.vfs import etree as ET
from tests.presentation.pptx_r9_helpers import NS, edited, load

DECK = "table-shadow"
SHADOW = ".//a:tblPr/a:effectLst/a:outerShdw"


def _table(pres) -> Shape:
    return next(s for s in pres.slides[0].shapes if s.tbl)


def test_the_shadow_is_read_with_the_defaults_of_the_schema() -> None:
    shadow = _table(load(DECK)).tbl["shadow"]
    assert shadow["c"] == "#FF0000" and shadow["a"] == 1.0
    assert (shadow["dist"], shadow["ang"], shadow["blur"]) == (10.0, 45.0, 0.0)


def test_the_shadow_survives_saving_once() -> None:
    before, after, data = edited(DECK)
    (old,), (new,) = before.findall(SHADOW, NS), after.findall(SHADOW, NS)
    assert ET.tostring(old, method="c14n", exclusive=True) == ET.tostring(
        new, method="c14n", exclusive=True
    )
    assert _table(read_pptx(io.BytesIO(data))).tbl["shadow"]["dist"] == 10.0


def test_the_borders_cast_a_red_shadow(qapp) -> None:
    pres = load(DECK)
    table = _table(pres)
    image = render_slide_high_fidelity(pres.slides[0], pres, 1920, 1080)
    k, off = 1920 / pres.w, 10 / 2**0.5

    def red(x: float, y: float) -> bool:
        spots = [image.pixelColor(int(x * k) + d, int(y * k) + d) for d in range(-2, 3)]
        return any(c.red() > 200 and c.green() < 120 for c in spots)

    right, bottom = table.x + table.w, table.y + table.h
    assert red(right + off, table.y + table.h / 2 + off)
    assert red(table.x + table.w / 4, bottom + off)
    assert red(table.x + table.w / 2 + off, table.y + table.h / 2)
    # The cells have no fill, so nothing is red between the lines or outside them.
    assert not red(table.x + table.w * 0.75, table.y + table.h / 2 + 3)
    assert not red(right + off + 6, bottom)
    del table.tbl["shadow"]
    plain = render_slide_high_fidelity(pres.slides[0], pres, 1920, 1080)
    assert plain.pixelColor(int((right + off) * k), int(bottom * k)).name() == "#ffffff"


def test_the_item_covers_its_shadow(qapp) -> None:
    table = _table(load(DECK))
    with_shadow = ShapeGraphicsItem(table).boundingRect()
    del table.tbl["shadow"]
    plain = ShapeGraphicsItem(table).boundingRect()
    assert with_shadow == plain.adjusted(-10, -10, 10, 10)


@pytest.mark.parametrize(
    ("cell", "styled", "centre", "edge"),
    [
        ({"fill": {"t": "solid", "c": "#112233"}}, True, True, True),
        ({"fill": {"t": "solid", "c": "#112233", "a": 0.0}}, True, False, False),
        ({"fill": {"t": "none"}}, True, False, False),
        ({}, False, False, True),
        ({"bd": {"l": {"w": 2.0, "c": "tx1"}, "r": None}}, True, False, True),
        ({"bd": {"l": {"w": 0.0, "c": "tx1"}}}, True, False, False),
        ({"bd": {"l": {"w": 2.0, "c": None}}}, True, False, False),
    ],
)
def test_what_a_cell_adds_to_the_shadow(cell, styled, centre, edge) -> None:
    path = table_silhouette([(cell, QRectF(0, 0, 40, 20))], styled)
    assert path.contains(QPointF(20, 10)) is centre
    assert path.contains(QPointF(0.2, 10)) is edge
