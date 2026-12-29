# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1206: a glow without a radius has none, on the slide and in the saved file."""

from __future__ import annotations

import io
from typing import Any

import pytest

from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.models.shape import glow_radius
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from atboffice.vfs import etree as ET
from tests.presentation.pptx_r9_helpers import (
    NS,
    SLIDE,
    add_textbox,
    edited,
    fixture,
    load,
    part,
    save,
    with_parts,
)

DECK = "shape-blur-effect"


def _with_radius(rad: str) -> bytes:
    glow = f'<a:glow rad="{rad}">'.encode()
    return with_parts(fixture(DECK), {SLIDE: lambda data: data.replace(b"<a:glow>", glow)})


def _left_of_the_circle(source: Any) -> int:
    """The red of the colour 2 points to the left of the circle, away from its shadow."""
    pres = read_pptx(source)
    shape = pres.slides[0].shapes[0]
    image = render_slide_high_fidelity(pres.slides[0], pres, 1000, round(1000 * pres.h / pres.w))
    k = 1000 / pres.w
    return image.pixelColor(round((shape.x - 2) * k), round((shape.y + shape.h / 2) * k)).red()


def test_no_radius_is_made_up() -> None:
    before, after, _data = edited(DECK)
    was, now = (ET.tostring(x.find(".//a:glow", NS), with_tail=False) for x in (before, after))
    assert now == was
    assert b"rad=" not in now
    assert load(DECK).slides[0].shapes[0].glow["rad"] == 0.0


@pytest.mark.parametrize(("rad", "saved"), [("63500", "63500"), ("50800", "50800"), ("0", None)])
def test_a_radius_in_the_file_is_kept(rad: str, saved: str | None) -> None:
    pres = read_pptx(io.BytesIO(_with_radius(rad)))
    add_textbox(pres)
    assert part(save(pres)).find(".//a:glow", NS).get("rad") == saved


def test_only_a_glow_with_a_radius_shows(qapp: Any) -> None:
    assert _left_of_the_circle(fixture(DECK)) > 248
    assert _left_of_the_circle(io.BytesIO(_with_radius("127000"))) < 235


def test_a_new_glow_without_a_radius_shows() -> None:
    assert glow_radius({"color": "#FFC000"}) == 4.0
    assert glow_radius({"rad": 0.0}) == 0.0
