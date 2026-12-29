# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1249: picture fills keep and show the recolouring and the crop of their picture."""

from __future__ import annotations

import io

import pytest
from PySide6.QtCore import QBuffer, QByteArray, QIODevice
from PySide6.QtGui import QColor, QImage

from atboffice.drawing.picture_effects import (
    PictureEffects,
    clean_effects,
    effects_of,
    has_effects,
    kept_effects,
)
from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.io.xml_utils import fill_to_xml
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.shape import Fill, Line, Shape
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from atboffice.vfs import etree as ET
from tests.presentation.pptx_r9_helpers import (
    NS,
    SLIDE,
    add_textbox,
    edited,
    load,
    part,
    save,
    with_parts,
)

DECK = "page_transparent_bitmap"
GRAY = "<a:grayscl/>"
LOCAL_DPI = (
    '<a:extLst><a:ext uri="{28A0092B-C50C-407E-A947-70E740481C1C}"><a14:useLocalDpi '
    'xmlns:a14="http://schemas.microsoft.com/office/drawing/2010/main" val="0"/></a:ext></a:extLst>'
)
SVG = (
    '<a:extLst><a:ext uri="{96DAC541-7B7A-43D3-8B79-37D633B846F1}"><s:svgBlip xmlns:s="urn:s" '
    f'xmlns:r="{NS["r"]}" r:embed="rId9"/></a:ext></a:extLst>'
)


def _png(left: str, right: str) -> bytes:
    image = QImage(8, 8, QImage.Format.Format_RGB32)
    for x in range(8):
        for y in range(8):
            image.setPixelColor(x, y, QColor(left if x < 4 else right))
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(data.data())


def _deck(blip: str, crop: str = "", geom: str = "homePlate", tile: bool = False) -> bytes:
    """A saved deck whose only shape is filled with a blue and red picture."""
    pres = load(DECK)
    pres.slides[0].bg = Fill.solid("#FFFFFF")
    fill = Fill.image_fill("ppt/media/t.png", tile, _png("#0000FF", "#FF0000"))
    pres.props.setdefault("_media_map", {})["ppt/media/t.png"] = fill.image_bytes
    pres.slides[0].shapes[:] = [
        Shape(id="pic", geom=geom, x=100, y=100, w=200, h=100, fill=fill, line=Line.none())
    ]

    def change(data: bytes) -> bytes:
        root = ET.fromstring(data)
        element = root.find(".//p:sp/p:spPr/a:blipFill/a:blip", NS)
        parsed = ET.fromstring(f'<a:blip xmlns:a="{NS["a"]}">{blip}</a:blip>')
        element.extend(list(parsed))
        if crop:
            element.addnext(ET.fromstring(f'<a:srcRect xmlns:a="{NS["a"]}" {crop}/>'))
        return bytes(ET.tostring(root))

    data = save(pres)
    return with_parts(data, {SLIDE: change}) if blip or crop else data


def _render(data: bytes) -> QImage:
    pres: Presentation = read_pptx(io.BytesIO(data))
    return render_slide_high_fidelity(pres.slides[0], pres, round(pres.w), round(pres.h))


def _resaved(data: bytes) -> ET.Element:
    pres = read_pptx(io.BytesIO(data))
    add_textbox(pres)
    return part(save(pres)).find(".//p:sp/p:spPr/a:blipFill", NS)


def test_a_grayscale_fill_is_painted_gray(qapp) -> None:
    image = _render(_deck(GRAY, "", "homePlate"))
    color = image.pixelColor(130, 150)
    assert color.red() == color.green() == color.blue() == pytest.approx(29, abs=2)
    assert _render(_deck("")).pixelColor(130, 150).blue() > 250  # the picture itself is blue


@pytest.mark.parametrize(
    ("blip", "left", "right"),
    [
        ('<a:biLevel thresh="20000"/>', "#000000", "#FFFFFF"),
        (
            '<a:clrChange><a:clrFrom><a:srgbClr val="0000FF"/></a:clrFrom><a:clrTo>'
            '<a:srgbClr val="0000FF"><a:alpha val="0"/></a:srgbClr></a:clrTo></a:clrChange>',
            "#FFFFFF",
            "#FF0000",
        ),
        ('<a:lum bright="100000"/>', "#8080FF", "#FF8080"),
    ],
)
def test_the_other_effects_are_painted_too(qapp, blip, left, right) -> None:
    image = _render(_deck(blip))
    for x, name in ((130, left), (230, right)):
        shown, wanted = image.pixelColor(x, 150), QColor(name)
        for channel in (QColor.red, QColor.green, QColor.blue):
            assert channel(shown) == pytest.approx(channel(wanted), abs=3)


@pytest.mark.parametrize("tile", [False, True])
def test_a_cropped_fill_shows_only_what_is_left(qapp, tile) -> None:
    image = _render(_deck("", 'l="50000"', tile=tile))
    assert image.pixelColor(130, 150) == QColor("#FF0000")
    assert image.pixelColor(230, 150) == QColor("#FF0000")


def test_a_negative_crop_leaves_room_around_the_picture(qapp) -> None:
    image = _render(_deck("", 'l="-100000"'))
    assert image.pixelColor(130, 150) == QColor("#FFFFFF")
    assert image.pixelColor(210, 150).blue() > 250


def test_the_effects_and_the_crop_are_saved(qapp) -> None:
    duotone = '<a:duotone><a:schemeClr val="accent1"/><a:srgbClr val="FFFFFF"/></a:duotone>'
    fill = _resaved(_deck(GRAY + duotone + LOCAL_DPI, 'l="10000" b="-2500"'))
    blip = fill.find("a:blip", NS)
    assert [ET.QName(el).localname for el in blip] == ["grayscl", "duotone", "extLst"]
    assert blip.find("a:duotone/a:schemeClr", NS).get("val") == "accent1"
    assert dict(fill.find("a:srcRect", NS).attrib) == {"l": "10000", "b": "-2500"}
    assert [ET.QName(el).localname for el in fill] == ["blip", "srcRect", "stretch"]


def test_the_opacity_stays_before_the_extensions() -> None:
    fill = Fill.image_fill("ppt/media/t.png")
    fill.alpha, fill.blip_effects = 0.5, GRAY.replace("/>", f' xmlns:a="{NS["a"]}"/>') + LOCAL_DPI
    fill.blip_effects = clean_effects(fill.blip_effects)
    blip = ET.fromstring(
        fill_to_xml(fill, embed_rid="rId1").replace(
            "<a:blipFill", f'<a:blipFill xmlns:a="{NS["a"]}" xmlns:r="{NS["r"]}"', 1
        )
    )[0]
    assert [ET.QName(el).localname for el in blip] == ["grayscl", "alphaModFix", "extLst"]


def test_a_new_fill_is_written_as_before() -> None:
    xml = fill_to_xml(Fill.image_fill("ppt/media/t.png"), embed_rid="rId1")
    assert '<a:blip r:embed="rId1"/><a:stretch>' in xml


def test_an_empty_crop_is_kept_and_a_plain_rectangle_is_still_a_picture(qapp) -> None:
    data = _deck(LOCAL_DPI, 'l="0"')
    assert _resaved(data).find("a:srcRect", NS) is not None
    plain = read_pptx(io.BytesIO(_deck(LOCAL_DPI, 'l="0"', geom="rect")))
    assert plain.slides[0].shapes[0].type == "image"


def test_a_recoloured_rectangle_stays_a_filled_shape(qapp) -> None:
    data = _deck(GRAY, geom="rect")
    shape = read_pptx(io.BytesIO(data)).slides[0].shapes[0]
    assert (shape.type, shape.fill.type) == ("shape", "img")
    assert _resaved(data).find("a:blip/a:grayscl", NS) is not None


def test_an_extension_that_names_another_part_is_left_out() -> None:
    root = ET.fromstring(f'<a:blip xmlns:a="{NS["a"]}">{GRAY}{SVG}</a:blip>')
    kept = kept_effects(root)
    assert "grayscl" in kept and "rId9" not in kept and "extLst" not in kept
    assert len(root) == 2  # the source is not changed


def test_the_fill_survives_its_dictionary() -> None:
    fill = Fill.image_fill("ppt/media/t.png")
    fill.blip_effects, fill.src_rect = clean_effects(GRAY), (0.1, 0.0, 0.0, 0.2)
    again = Fill.from_dict(fill.to_dict())
    assert (again.blip_effects, again.src_rect) == (fill.blip_effects, fill.src_rect)
    assert again.alters_picture
    plain = Fill.image_fill("ppt/media/t.png")
    assert not plain.alters_picture
    assert "blip_effects" not in plain.to_dict() and "src_rect" not in plain.to_dict()


@pytest.mark.parametrize("markup", ["<a:grayscl", "</a:blip><x/>", 7, None, ""])
def test_markup_that_cannot_be_read_is_dropped(markup) -> None:
    assert clean_effects(markup) == ""


def test_effects_are_read_as_for_a_picture() -> None:
    assert effects_of("") == PictureEffects()
    assert effects_of('<a:lum bright="70000" contrast="-70000"/>').color_mode == "washout"
    assert effects_of('<a:lum bright="20%"/>').brightness == pytest.approx(0.2)
    assert effects_of("<a:biLevel/>").bilevel_thresh == 0.5
    assert has_effects(GRAY) and not has_effects(LOCAL_DPI)


def test_the_pentagon_of_the_deck_is_gray_and_stays_so(qapp) -> None:
    pres = load("tdf112209")
    image = render_slide_high_fidelity(pres.slides[0], pres, round(pres.w), round(pres.h))
    for x, y in ((50, 100), (120, 200), (150, 330)):
        color = image.pixelColor(x, y)
        assert color.red() == color.green() == color.blue()
        assert 100 < color.red() < 200
    _before, after, _data = edited("tdf112209")
    fill = after.find(".//p:sp/p:spPr/a:blipFill", NS)
    assert fill.find("a:blip/a:grayscl", NS) is not None
    assert fill.find("a:blip/a:extLst", NS) is not None
    assert fill.find("a:srcRect", NS) is not None
    assert fill.find("a:stretch/a:fillRect", NS).get("t") == "8"
