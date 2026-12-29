# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1207: SmartArt text turned back half round against its shape (``dsp:txXfrm``) is upright."""

from __future__ import annotations

import io
from typing import Any

import pytest

from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from tests.presentation.pptx_r9_helpers import edited, fixture, load, names, part, with_parts

DECK = "tdf145528_SmartArt_Matrix"
DRAWING = "ppt/diagrams/drawing1.xml"
WIDTH = 960


def _shapes(pres: Presentation) -> dict[str, Shape]:
    (frame,) = pres.slides[0].shapes
    return {kid.text.plain_text: kid for kid in frame.kids}


def _text_box(pres: Presentation, label: str) -> tuple[Any, list[tuple[int, int]]]:
    """The slide, and where the ink of ``label`` is in the quarter that holds it."""
    image = render_slide_high_fidelity(pres.slides[0], pres, WIDTH, round(WIDTH * pres.h / pres.w))
    kid, k = _shapes(pres)[label], WIDTH / pres.w
    cx, cy = (kid.x + kid.w / 2) * k, (kid.y + kid.h / 2) * k
    ink = [
        (x, y)
        for x in range(round(cx - 120), round(cx + 100))
        for y in range(round(cy - 5), round(cy + 85))
        if max(image.pixelColor(x, y).getRgb()[:3]) < 60
    ]
    assert ink
    return image, ink


def test_the_label_is_turned_back(qapp: Any) -> None:
    kids = _shapes(load(DECK))
    assert {k: v.text.body_rot for k, v in kids.items() if k in ("Calc", "Impress")} == {
        "Calc": None,
        "Impress": 180.0,
    }
    # The quarter turns keep their text direction.
    assert (kids["Writer"].text.vert, kids["Draw"].text.vert) == ("vert", "vert270")
    assert kids["Writer"].text.body_rot is None and kids["Draw"].text.body_rot is None


def test_the_label_is_level_with_its_neighbour(qapp: Any) -> None:
    pres = load(DECK)
    _image, impress = _text_box(pres, "Impress")
    _image, draw = _text_box(pres, "Draw")
    # "Impress" has a descender; the tops of the capitals line up.
    assert min(y for _x, y in impress) == pytest.approx(min(y for _x, y in draw), abs=3)


def test_the_label_is_not_upside_down(qapp: Any) -> None:
    _image, ink = _text_box(load(DECK), "Impress")
    # Its first letter is a plain stem from top to baseline; an upside-down one ends in an I.
    left, right = min(x for x, _y in ink), max(x for x, _y in ink)
    top, bottom = min(y for _x, y in ink), max(y for _x, y in ink)
    first = [y for x, y in ink if x <= left + 2]
    last = [y for x, y in ink if x >= right - 2]
    assert min(first) == top and max(first) < bottom  # the p goes below it
    assert min(last) > top + 4  # an s is lower than a capital


def test_a_level_shape_keeps_its_insets_in_place(qapp: Any) -> None:
    turned = b'<a:xfrm rot="10800000"><a:off x="0" y="2160000"/>'
    level = b'<a:xfrm><a:off x="0" y="2160000"/>'
    source = with_parts(fixture(DECK), {DRAWING: lambda data: data.replace(turned, level)})
    ours = _shapes(read_pptx(io.BytesIO(source)))["Impress"].text
    theirs = _shapes(load(DECK))["Impress"].text
    assert ours.body_rot == theirs.body_rot == 180.0
    left, top, right, bottom = ours.insets
    assert top > bottom
    assert theirs.insets == (right, bottom, left, top)


def test_the_diagram_is_saved_whole(qapp: Any) -> None:
    _before, _after, data = edited(DECK)
    assert names(fixture(DECK)) <= names(data)
    assert len(part(data, DRAWING).findall(".//{*}txXfrm")) == 5
