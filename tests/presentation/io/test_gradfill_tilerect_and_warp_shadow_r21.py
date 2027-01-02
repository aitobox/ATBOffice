# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1366: gradients keep their tile and theme colours, and text shadows lean as in PowerPoint."""

from __future__ import annotations

import dataclasses
import io

import pytest
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QImage, QPainter

from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.io.xml_utils import fill_to_xml
from atboffice.modules.presentation.models.shape import Fill, Shadow
from atboffice.modules.presentation.models.text import Paragraph, TextBody, TextRun
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from atboffice.modules.presentation.views.text_editor import ShapeTextEditorItem
from atboffice.modules.presentation.views.text_warp import warp_overhang
from tests.presentation.pptx_r9_helpers import NS, add_textbox, fixture, load, names, part, save

DECK = "tdf114848"


def _saved(pres):
    add_textbox(pres)
    data = save(pres)
    return data, part(data).findall(".//p:sp", NS)[1].find("p:spPr/a:gradFill", NS)


def _colors(grad) -> list[tuple[str, list[tuple[str, str]]]]:
    found = grad.findall("a:gsLst/a:gs/a:schemeClr", NS)
    return [(c.get("val"), [(m.tag.split("}")[1], m.get("val")) for m in c]) for c in found]


def test_the_gradient_is_saved_as_it_was(qapp) -> None:
    data, grad = _saved(load(DECK))
    before = part(fixture(DECK)).findall(".//p:sp", NS)[1].find("p:spPr/a:gradFill", NS)
    assert dict(grad.find("a:tileRect", NS).attrib) == {"l": "-100000", "t": "-100000"}
    assert grad.get("flip") == "none"
    assert _colors(grad) == _colors(before) and len(_colors(grad)) == 3
    assert [child.tag for child in grad] == [child.tag for child in before]  # the schema's order
    assert names(fixture(DECK)) <= names(data)
    again = read_pptx(io.BytesIO(data)).slides[0].shapes[1].fill
    assert again == load(DECK).slides[0].shapes[1].fill


def test_a_stop_with_a_new_colour_is_saved_with_that(qapp) -> None:
    pres = load(DECK)
    fill = pres.slides[0].shapes[1].fill
    fill.stops[0]["c"] = "#123456"
    _data, grad = _saved(pres)
    first = grad.find("a:gsLst/a:gs", NS)
    assert first.find("a:srgbClr", NS).get("val") == "123456"
    assert len(_colors(grad)) == 2


def test_under_another_theme_a_stop_keeps_the_colour_it_shows(qapp) -> None:
    pres = load(DECK)
    for design in pres.designs.values():
        design.colors.accent5 = "#010203"
    _data, grad = _saved(pres)
    assert grad.find("a:gsLst/a:gs/a:srgbClr", NS).get("val") == "4BACC6"


def test_a_gradient_survives_as_plain_data() -> None:
    fill = load(DECK).slides[0].shapes[1].fill
    assert fill.tile_rect == (-1.0, -1.0, 0.0, 0.0)
    assert Fill.from_dict(fill.to_dict()) == fill
    plain = Fill.gradient([{"p": 0.0, "c": "#FFFFFF"}, {"p": 1.0, "c": "#000000"}])
    assert "tile_rect" not in plain.to_dict() and "tileRect" not in fill_to_xml(plain)
    assert Fill.from_dict({**plain.to_dict(), "tile_flip": '"/>'}).tile_flip is None


def test_an_empty_tile_is_kept() -> None:
    plain = Fill.gradient([{"p": 0.0, "c": "#FFFFFF"}, {"p": 1.0, "c": "#000000"}])
    plain.tile_rect = (0.0, 0.0, 0.0, 0.0)
    assert fill_to_xml(plain).endswith("<a:tileRect/></a:gradFill>")
    assert Fill.from_dict(plain.to_dict()).tile_rect == (0.0, 0.0, 0.0, 0.0)


def _ink(body: TextBody) -> list[tuple[int, int]]:
    image = QImage(300, 120, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.white)
    painter = QPainter(image)
    ShapeTextEditorItem.render_static_text(painter, body, QRectF(50, 30, 200, 60))
    painter.end()
    return [(x, y) for x in range(300) for y in range(120) if image.pixel(x, y) != 0xFFFFFFFF]


def _shadowed(warp: str | None, skew: str | None = None, **look: float) -> TextBody:
    shadow = Shadow(alpha=0.8, **look)
    if skew:
        shadow.src = {"attrs": {"kx": skew}, "read": {}}
    run = TextRun(text="HHH", size=40.0, color="#FFFFFF", font="Arial")
    run = dataclasses.replace(run, shadow=True, shadow_fx=shadow)
    body = TextBody(insets=(0.0,) * 4, paragraphs=[Paragraph(level=0, props={}, runs=[run])])
    body.warp = warp
    return body


def test_warped_text_has_its_shadow(qapp) -> None:
    flat = _ink(_shadowed("textPlain", blur=0.0, dist=10.0, angle=90.0))
    assert flat and max(y for _x, y in flat) == pytest.approx(99, abs=3)
    halo = _ink(_shadowed("textTriangleInverted", blur=5.0, dist=0.0, angle=60.0))
    assert min(y for _x, y in halo) < 30
    assert warp_overhang(_shadowed("textPlain", blur=5.0, dist=10.0)) == 15.0
    assert warp_overhang(_shadowed(None, blur=5.0, dist=10.0)) == 0.0


def test_a_slanted_shadow_leans_to_the_right(qapp) -> None:
    look = {"blur": 0.0, "dist": 0.0, "sy": 0.3, "algn": "bl"}
    straight = max(x for x, _y in _ink(_shadowed(None, **look)))
    leaning = max(x for x, _y in _ink(_shadowed(None, skew="-1800000", **look)))
    assert leaning > straight + 15


def test_an_unreadable_slant_is_none() -> None:
    for raw in ("x", None, "5400000"):  # a right angle has no tangent
        assert Shadow(src={"attrs": {"kx": raw}}).skew == (0.0, 0.0)
    assert Shadow().skew == (0.0, 0.0)


def test_the_slide_looks_as_in_powerpoint(qapp) -> None:
    pres = load(DECK)
    image = render_slide_high_fidelity(pres.slides[0], pres, 1108, 831)

    def darkest(cols: range, rows: range) -> int:
        return min(image.pixelColor(x, y).lightness() for x in cols for y in rows)

    # Beside the last letter of "Perspective", and not before the first of its line.
    assert darkest(range(942, 956), range(92, 112)) < 245
    assert darkest(range(110, 130), range(92, 125)) > 250
    # Round the letters of the last line, which have a white outline.
    assert darkest(range(450, 620), range(786, 792)) < 250
