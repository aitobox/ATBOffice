# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1101: a chart's own theme colours (``themeOverride``)."""

from __future__ import annotations

import zipfile

from atboffice.modules.presentation.io.pptx_reader import PptxReader
from atboffice.modules.presentation.models.designs import ColorScheme
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from tests.presentation.pptx_r9_helpers import add_textbox, fixture, load, save

DECK = "chart-theme-override"
PARTS = ("ppt/theme/themeOverride1.xml", "ppt/charts/_rels/chart1.xml.rels")


def test_series_take_the_overridden_accent() -> None:
    chart = next(s for s in load(DECK).slides[0].shapes if s.type == "chart").chart
    assert chart["series"][0]["color"].upper() == "#FF0000"


def test_the_bars_are_red(qapp) -> None:
    pres = load(DECK)
    image = render_slide_high_fidelity(pres.slides[0], pres, 600, round(600 * pres.h / pres.w))
    colors = {
        image.pixelColor(x, y).name() for x in range(0, 600, 3) for y in range(0, image.height(), 3)
    }
    assert "#ff0000" in colors and "#4472c4" not in colors


def test_the_override_is_saved() -> None:
    pres = load(DECK)
    add_textbox(pres)
    out = save(pres)
    import io

    with zipfile.ZipFile(fixture(DECK)) as before, zipfile.ZipFile(io.BytesIO(out)) as after:
        for name in PARTS:
            assert after.read(name) == before.read(name)


def test_only_the_colours_given_are_overridden() -> None:
    class Package:
        def has_part(self, part: str) -> bool:
            return part == "ppt/theme/themeOverride9.xml"

        def read_part(self, part: str) -> bytes:
            return (
                b'<a:themeOverride xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
                b'<a:clrScheme name="x"><a:accent2><a:srgbClr val="00FF00"/></a:accent2>'
                b"</a:clrScheme></a:themeOverride>"
            )

    class Rel:
        type = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/themeOverride"
        target = "../theme/themeOverride9.xml"
        is_external = False

    reader = PptxReader.__new__(PptxReader)
    reader.package = Package()
    base = ColorScheme(accent1="#111111", accent2="#222222")
    scheme = reader._overridden_scheme("ppt/charts/chart1.xml", [Rel()], base)
    assert (scheme.accent1, scheme.accent2) == ("#111111", "#00FF00")
    assert base.accent2 == "#222222"
    assert reader._overridden_scheme("ppt/charts/chart1.xml", [], base) is base
