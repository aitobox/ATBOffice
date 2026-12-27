# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1100: glows and shadows in a theme colour, on the slide and in the saved file."""

from __future__ import annotations

import io

import pytest

from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.models.designs import apply_color_mods
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from atboffice.vfs import etree as ET
from tests.presentation.pptx_r9_helpers import NS, edited, fixture, load, part, save

DECK = "shape-glow-effect"
GLOW = "accent4|satMod=175000"


def _with_effects(effects: str) -> bytes:
    """The deck with other effects on its shape."""
    import zipfile

    out = io.BytesIO()
    with zipfile.ZipFile(fixture(DECK)) as src, zipfile.ZipFile(out, "w") as dst:
        for name in src.namelist():
            data = src.read(name)
            if name == "ppt/slides/slide1.xml":
                text = data.decode()
                start, end = text.index("<a:effectLst>"), text.index("</a:effectLst>")
                data = (text[:start] + "<a:effectLst>" + effects + text[end:]).encode()
            dst.writestr(name, data)
    return out.getvalue()


def test_the_glow_keeps_its_theme_colour() -> None:
    glow = load(DECK).slides[0].shapes[0].glow
    assert glow["color"] == GLOW
    assert glow["alpha"] == pytest.approx(0.4)


def test_the_glow_is_saved_as_it_was() -> None:
    before, after, _data = edited(DECK)
    was, now = (ET.tostring(x.find(".//a:glow", NS)) for x in (before, after))
    assert was == now


def test_the_glow_is_bright_yellow(qapp) -> None:
    pres = load(DECK)
    shape = pres.slides[0].shapes[0]
    image = render_slide_high_fidelity(pres.slides[0], pres, 1000, round(1000 * pres.h / pres.w))
    k = 1000 / pres.w
    x, y = round((shape.x - 2) * k), round((shape.y + shape.h / 2) * k)
    halo = image.pixelColor(x, y)
    assert halo.red() > 250 and halo.green() > 240 and halo.blue() < 225


def test_saturation_past_the_full_one_moves_the_hue_as_in_powerpoint() -> None:
    mods = [{"name": "satMod", "val": 175000.0}]
    # PowerPoint's halo at 40% on white is FFF99A.
    assert apply_color_mods("#FFC000", mods, clamp_saturation=False) == "#FFF000"
    assert apply_color_mods("#FFC000", mods) == "#FFC000"


def test_a_shadow_in_a_theme_colour() -> None:
    clr = '<a:schemeClr val="accent2"><a:lumMod val="50000"/><a:alpha val="60000"/></a:schemeClr>'
    source = _with_effects(f'<a:outerShdw blurRad="50800" dist="38100" dir="0">{clr}</a:outerShdw>')
    pres = read_pptx(io.BytesIO(source))
    shadow = pres.slides[0].shapes[0].shadow
    assert (shadow.color, shadow.alpha) == ("accent2|lumMod=50000", pytest.approx(0.6))
    saved = part(save(pres)).find(".//a:outerShdw/a:schemeClr", NS)
    assert saved.get("val") == "accent2"
    assert saved.find("a:lumMod", NS).get("val") == "50000"


def test_a_transform_without_a_value_becomes_a_plain_colour() -> None:
    clr = '<a:schemeClr val="accent4"><a:gray/></a:schemeClr>'
    pres = read_pptx(io.BytesIO(_with_effects(f'<a:glow rad="63500">{clr}</a:glow>')))
    assert pres.slides[0].shapes[0].glow["color"].startswith("#")


def test_a_text_shadow_in_a_theme_colour() -> None:
    from atboffice.modules.presentation.io.pptx_reader import PptxReader

    ns = NS["a"]
    r_pr = ET.fromstring(
        f'<a:rPr xmlns:a="{ns}"><a:effectLst><a:outerShdw dist="38100"><a:schemeClr val="accent4">'
        '<a:satMod val="175000"/></a:schemeClr></a:outerShdw></a:effectLst></a:rPr>'
    )
    reader = PptxReader.__new__(PptxReader)
    assert reader._parse_shadow(r_pr).color == GLOW
