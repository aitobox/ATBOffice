# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1074: picture fills keep their opacity and tiling, on the canvas and in the file."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QRectF
from PySide6.QtGui import QColor, QImage, QPixmap

from atboffice.drawing.picture_tile import clean_tile, percentage, tile_to_xml
from atboffice.drawing.picture_tile_painter import natural_size_pt, tile_brush
from atboffice.modules.presentation.io.pptx_shape_parser import _blip_opacity
from atboffice.modules.presentation.io.xml_utils import fill_to_xml
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.shape import Fill, Shape
from atboffice.modules.presentation.models.text import TextBody
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from atboffice.vfs import etree as ET
from tests.presentation.pptx_r9_helpers import NS, add_textbox, edited, load, part, save

DECK = "page_transparent_bitmap"
TILE = {"tx": "12700", "ty": "-25400", "sx": "50000", "sy": "200000", "flip": "xy", "algn": "ctr"}


def _png(left: str = "#FF0000", right: str = "#FF0000", size: int = 8) -> bytes:
    image = QImage(size, size, QImage.Format.Format_RGB32)
    for x in range(size):
        for y in range(size):
            image.setPixelColor(x, y, QColor(left if x < size // 2 else right))
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(data.data())


def _picture_deck(fill: Fill, **kwargs) -> Presentation:
    pres = load(DECK)
    pres.slides[0].bg = Fill.solid("#FFFFFF")
    data = fill.image_bytes
    assert data is not None
    pres.props.setdefault("_media_map", {})[fill.image_path] = data
    pres.slides[0].shapes[:] = [Shape(id="pic", x=100, y=100, w=200, h=100, fill=fill, **kwargs)]
    return pres


def test_the_slide_background_keeps_its_opacity_and_tile() -> None:
    before, after, _data = edited(DECK)
    for slide in (before, after):
        fill = slide.find(".//p:bgPr/a:blipFill", NS)
        assert fill.find("a:blip/a:alphaModFix", NS).get("amt") == "51000"
        assert dict(fill.find("a:tile", NS).attrib) == {}
        assert fill.find("a:stretch", NS) is None


def test_the_background_shows_the_white_paper_through(qapp) -> None:
    pres = load(DECK)
    clear = render_slide_high_fidelity(pres.slides[0], pres, 400, 300)
    pres.slides[0].bg.alpha = 1.0
    solid = render_slide_high_fidelity(pres.slides[0], pres, 400, 300)
    for x, y in ((13, 17), (120, 90), (333, 251)):
        for channel in (QColor.red, QColor.green, QColor.blue):
            expected = channel(solid.pixelColor(x, y)) * 0.51 + 255 * 0.49
            assert channel(clear.pixelColor(x, y)) == pytest.approx(expected, abs=3)


def test_a_tiled_shape_fill_round_trips_with_every_attribute(qapp) -> None:
    fill = Fill.image_fill("ppt/media/t.png", tile=True, image_bytes=_png())
    fill.tile_attrs, fill.alpha = dict(TILE), 0.25
    data = save(_picture_deck(fill))
    xml = part(data).find(".//p:sp/p:spPr/a:blipFill", NS)
    assert dict(xml.find("a:tile", NS).attrib) == TILE
    assert xml.find("a:blip/a:alphaModFix", NS).get("amt") == "25000"

    from tests.presentation.pptx_r9_helpers import io, read_pptx

    again = read_pptx(io.BytesIO(data))
    (shape,) = again.slides[0].shapes
    assert shape.type == "shape"  # not turned into a picture, which has no tiles
    assert (shape.fill.tile, shape.fill.tile_attrs, shape.fill.alpha) == (True, TILE, 0.25)
    add_textbox(again)
    kept = part(save(again)).find(".//p:sp/p:spPr/a:blipFill/a:tile", NS)
    assert dict(kept.attrib) == TILE


def test_a_stretched_shape_fill_is_painted_see_through(qapp) -> None:
    fill = Fill.image_fill("ppt/media/t.png", image_bytes=_png())
    fill.alpha = 0.5
    pres = _picture_deck(fill, text=TextBody.from_text("x"))
    image = render_slide_high_fidelity(pres.slides[0], pres, round(pres.w), round(pres.h))
    pixel = image.pixelColor(280, 180)
    assert pixel.red() == 255
    assert pixel.green() == pytest.approx(128, abs=3)


def test_an_opaque_stretched_fill_is_written_as_before() -> None:
    fill = Fill.image_fill("ppt/media/t.png")
    assert fill_to_xml(fill, embed_rid="rId7") == (
        '<a:blipFill dpi="0" rotWithShape="1"><a:blip r:embed="rId7"/>'
        "<a:stretch><a:fillRect/></a:stretch></a:blipFill>"
    )
    assert "a" not in fill.to_dict() and "tile_attrs" not in fill.to_dict()


def test_a_copied_fill_keeps_opacity_and_tile() -> None:
    fill = Fill.image_fill("m", tile=True)
    fill.alpha, fill.tile_attrs = 0.4, dict(TILE)
    assert Fill.from_dict(fill.to_dict()) == fill


def test_tile_attributes_are_checked() -> None:
    assert clean_tile({"tx": "abc", "sx": "nan", "flip": "z", "algn": "br", "x": "1"}) == {
        "algn": "br"
    }
    assert tile_to_xml({}) == "<a:tile/>"
    assert tile_to_xml(None).endswith('sx="100000" sy="100000" flip="none" algn="tl"/>')


def test_percentages_may_be_written_with_a_percent_sign() -> None:
    assert (percentage("51%", 0.0), percentage("51000", 0.0)) == (51000.0, 51000.0)
    assert percentage("x%", 7.0) == percentage("inf", 7.0) == 7.0
    assert clean_tile({"sx": "50%", "tx": "1e300"}) == {"sx": "50000"}
    blip = ET.fromstring(f'<a:blip xmlns:a="{NS["a"]}"><a:alphaModFix amt="51%"/></a:blip>')
    assert _blip_opacity(blip) == 0.51


@pytest.mark.parametrize(
    ("attrs", "origin"),
    [
        ({}, (10.0, 20.0)),
        ({"algn": "ctr"}, (57.0, 42.0)),
        ({"algn": "br"}, (104.0, 64.0)),
        ({"tx": "12700", "ty": "25400"}, (11.0, 22.0)),
    ],
)
def test_the_first_tile_is_placed_by_alignment_and_offset(qapp, attrs, origin) -> None:
    pix = QPixmap(8, 8)
    brush = tile_brush(pix, (6.0, 6.0), QRectF(10, 20, 100, 50), attrs)
    placed = brush.transform()
    assert (placed.dx(), placed.dy()) == pytest.approx(origin)
    assert placed.m11() == pytest.approx(0.75)


def test_a_flipped_tile_repeats_mirrored(qapp) -> None:
    pix = QPixmap.fromImage(QImage.fromData(_png("#FF0000", "#0000FF")))
    cell = tile_brush(pix, (8.0, 8.0), QRectF(0, 0, 50, 50), {"flip": "x"}).texture().toImage()
    assert (cell.width(), cell.height()) == (16, 8)
    colors = [cell.pixelColor(x, 2).name() for x in (1, 6, 9, 14)]
    assert colors == ["#ff0000", "#0000ff", "#0000ff", "#ff0000"]


def test_a_tile_is_as_large_as_the_picture_prints(qapp) -> None:
    image = QImage(150, 75, QImage.Format.Format_RGB32)
    assert natural_size_pt(image) == pytest.approx((112.5, 56.25))  # none named: 96 dpi
    image.setDotsPerMeterX(5906)
    image.setDotsPerMeterY(5906)
    assert natural_size_pt(image) == pytest.approx((72.0, 36.0), abs=0.05)  # 150 dpi
