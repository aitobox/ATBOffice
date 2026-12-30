# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1277: the focus of a path gradient may lie outside its shape."""

from __future__ import annotations

import pytest

from atboffice.drawing.dml import parse_fill
from atboffice.modules.presentation.models.shape import Fill
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from atboffice.vfs import etree as ET
from tests.presentation.pptx_r9_helpers import NS, edited, load

DECK = "tdf94238"
FOCUS = {"l": "50000", "t": "150000", "r": "50000", "b": "-50000"}


def test_the_focus_is_read_and_saved_as_it_is() -> None:
    before, after, _data = edited(DECK)
    for slide in (before, after):
        assert [dict(el.attrib) for el in slide.iterfind(".//a:fillToRect", NS)] == [FOCUS]
    fill = next(s.fill for s in load(DECK).slides[0].shapes if s.fill and s.fill.type == "grad")
    assert fill.fill_to_rect == (0.5, 1.5, 0.5, -0.5)
    assert Fill.from_dict(fill.to_dict()).fill_to_rect == fill.fill_to_rect


def test_the_shared_reader_keeps_the_focus_too() -> None:
    xml = (
        f'<a:gradFill xmlns:a="{NS["a"]}"><a:gsLst><a:gs pos="0"><a:srgbClr val="FFFFFF"/></a:gs>'
        '<a:gs pos="100000"><a:srgbClr val="000000"/></a:gs></a:gsLst><a:path path="circle">'
        '<a:fillToRect l="50000" t="150000" r="50000" b="-50000"/></a:path></a:gradFill>'
    )
    holder = ET.Element("spPr")
    holder.append(ET.fromstring(xml))
    fill = parse_fill(holder, {})
    assert fill is not None and fill.fill_to_rect == (0.5, 1.5, 0.5, -0.5)


def test_the_light_comes_from_below_the_shape(qapp) -> None:
    pres = load(DECK)
    shape = next(s for s in pres.slides[0].shapes if s.fill and s.fill.type == "grad")
    image = render_slide_high_fidelity(pres.slides[0], pres, round(pres.w), round(pres.h))

    def light(down: float) -> int:
        return image.pixelColor(round(shape.x + shape.w / 2), round(shape.y + shape.h * down)).red()

    assert light(0.1) == 0
    assert light(0.97) == pytest.approx(81, abs=15)  # PowerPoint 2010; it was 133
    assert light(0.5) < light(0.7) < light(0.97)
