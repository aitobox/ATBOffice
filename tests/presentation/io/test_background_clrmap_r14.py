# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1165: the scheme colours of a background go through the master's colour map."""

from __future__ import annotations

import io
import re

from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from tests.presentation.pptx_r9_helpers import NS, add_textbox, fixture, part, save, with_parts

DECK = "bulletColor"
MASTER = "ppt/slideMasters/slideMaster1.xml"
THEME = "ppt/theme/theme1.xml"
SLIDE = "ppt/slides/slide1.xml"
GRADIENT = (
    b'<a:gradFill rotWithShape="0"><a:gsLst><a:gs pos="0"><a:schemeClr val="bg1"/></a:gs>'
    b'<a:gs pos="100000"><a:schemeClr val="bg1"><a:shade val="46275"/></a:schemeClr></a:gs>'
    b'</a:gsLst><a:lin ang="5400000" scaled="1"/></a:gradFill>'
)
BG_PR = b"<p:bg><p:bgPr>%s<a:effectLst/></p:bgPr></p:bg>"
BLACK_BG1 = (
    b'<a:overrideClrMapping bg1="dk1" tx1="lt1" bg2="dk2" tx2="lt2" accent1="accent1" '
    b'accent2="accent2" accent3="accent3" accent4="accent4" accent5="accent5" '
    b'accent6="accent6" hlink="hlink" folHlink="folHlink"/>'
)


def _theme(xml: bytes) -> bytes:
    """Blue dk2, yellow lt1, as in the deck of the issue."""
    for slot, value in ((b"dk1", b"000000"), (b"lt1", b"FFFF00"), (b"dk2", b"0066CC")):
        xml = re.sub(
            rb"<a:%s>.*?</a:%s>" % (slot, slot),
            b'<a:%s><a:srgbClr val="%s"/></a:%s>' % (slot, value, slot),
            xml,
            count=1,
            flags=re.S,
        )
    return xml


def _deck(background: bytes, slide_override: bytes = b"", theme=_theme) -> Presentation:
    def master(xml: bytes) -> bytes:
        xml = re.sub(rb"<p:bg>.*?</p:bg>", b"", xml, flags=re.S)
        xml = xml.replace(b"<p:cSld>", b"<p:cSld>" + background, 1)
        return re.sub(rb'<p:clrMap bg1="lt1" tx1="dk1"', b'<p:clrMap bg1="dk2" tx1="lt1"', xml)

    changes = {MASTER: master, THEME: theme}
    if slide_override:
        changes[SLIDE] = lambda xml: xml.replace(b"<a:masterClrMapping/>", slide_override)
    return read_pptx(io.BytesIO(with_parts(fixture(DECK), changes)))


def _top_left(pres: Presentation) -> str:
    image = render_slide_high_fidelity(pres.slides[0], pres, 400, round(400 * pres.h / pres.w))
    return image.pixelColor(3, 0).name()


def test_a_master_gradient_takes_the_mapped_colour(qapp) -> None:
    pres = _deck(BG_PR % GRADIENT)
    stops = pres.slides[0].bg.stops
    assert stops[0]["c"] == "#0066CC"
    assert stops[1]["c"] not in ("#0066CC", "#FFFF00")
    assert _top_left(pres) in ("#0066cc", "#0065cb", "#0066cb")


def test_a_theme_background_gradient_takes_the_mapped_colour() -> None:
    def theme(xml: bytes) -> bytes:
        fill = GRADIENT.replace(b'"bg1"', b'"phClr"')
        return re.sub(
            rb"<a:bgFillStyleLst>.*?</a:bgFillStyleLst>",
            b"<a:bgFillStyleLst>" + fill * 3 + b"</a:bgFillStyleLst>",
            _theme(xml),
            flags=re.S,
        )

    ref = b'<p:bg><p:bgRef idx="1002"><a:schemeClr val="bg1"/></p:bgRef></p:bg>'
    assert _deck(ref, theme=theme).slides[0].bg.stops[0]["c"] == "#0066CC"


def test_a_slide_override_reaches_an_inherited_gradient() -> None:
    slide = _deck(BG_PR % GRADIENT, BLACK_BG1).slides[0]
    assert slide.bg.stops[0]["c"] == "#000000"


def test_a_plain_colour_still_follows_the_override_of_the_slide(qapp) -> None:
    solid = BG_PR % b'<a:solidFill><a:schemeClr val="bg1"/></a:solidFill>'
    assert _deck(solid).slides[0].bg.color == "bg1"
    assert _top_left(_deck(solid)) == "#0066cc"
    assert _top_left(_deck(solid, BLACK_BG1)) == "#000000"


def test_an_inherited_background_is_not_written_to_the_slide() -> None:
    for override in (b"", BLACK_BG1):
        pres = _deck(BG_PR % GRADIENT, override)
        add_textbox(pres)
        assert part(save(pres)).find("p:cSld/p:bg", NS) is None
