"""#732: layout connector lines, footer placeholder styles, plain table grids, picture fillRect."""

from __future__ import annotations

import io
import re
import zipfile

import pytest
from PySide6.QtCore import QBuffer, QIODevice, QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.io.pptx_writer import write_pptx
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.shape import Fill


def _patched(edits: dict[str, object], extra: dict[str, bytes] | None = None) -> bytes:
    src = zipfile.ZipFile(io.BytesIO(write_pptx(Presentation.create_new())))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as dst:
        for item in src.infolist():
            data = src.read(item.filename)
            edit = edits.get(item.filename)
            if callable(edit):
                data = edit(data.decode("utf-8")).encode("utf-8")
            dst.writestr(item, data)
        for name, data in (extra or {}).items():
            dst.writestr(name, data)
    return out.getvalue()


def _add_to_tree(fragment: str):
    return lambda xml: xml.replace("</p:spTree>", fragment + "</p:spTree>", 1)


def _layout_part(deck: bytes) -> str:
    rels = zipfile.ZipFile(io.BytesIO(deck)).read("ppt/slides/_rels/slide1.xml.rels").decode()
    match = re.search(r"slideLayouts/(slideLayout\d+\.xml)", rels)
    assert match
    return f"ppt/slideLayouts/{match.group(1)}"


def _render(pres: Presentation) -> QImage:
    from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity

    return render_slide_high_fidelity(
        slide=pres.slides[0], presentation=pres, width=960, height=540
    )


_DIVIDER = (
    '<p:cxnSp><p:nvCxnSpPr><p:cNvPr id="77" name="Divider"/><p:cNvCxnSpPr/>'
    '<p:nvPr userDrawn="1"/></p:nvCxnSpPr><p:spPr><a:xfrm><a:off x="0" y="6073864"/>'
    '<a:ext cx="12192000" cy="0"/></a:xfrm><a:prstGeom prst="line"><a:avLst/></a:prstGeom>'
    '<a:ln w="12700"><a:solidFill><a:srgbClr val="000000"/></a:solidFill></a:ln></p:spPr>'
    "</p:cxnSp>"
)


def _dark_samples(pres: Presentation) -> int:
    img = _render(pres)
    y = round(6073864 / 914400 * 72 * img.height() / pres.h)
    return sum(
        1
        for x in range(0, img.width(), 20)
        if any(QColor(img.pixel(x, yy)).lightness() < 80 for yy in range(y - 2, y + 3))
    )


def test_layout_and_master_connector_lines_are_drawn(qapp) -> None:
    base = write_pptx(Presentation.create_new())
    without = _dark_samples(read_pptx(io.BytesIO(base)))
    assert without < 3
    for part in (_layout_part(base), "ppt/slideMasters/slideMaster1.xml"):
        deck = _patched({part: _add_to_tree(_DIVIDER)})
        assert _dark_samples(read_pptx(io.BytesIO(deck))) > 20, part


def test_footer_placeholders_take_other_style_not_body_bullets(qapp) -> None:
    def master(xml: str) -> str:
        # Give the body style a square bullet, as many corporate masters do.
        return xml.replace(
            "<p:bodyStyle><a:lvl1pPr",
            '<p:bodyStyle><a:lvl1pPr><a:buFont typeface="Wingdings"/><a:buChar char="&#9632;"/>'
            "</a:lvl1pPr><a:lvl1pPr",
            1,
        )

    master_xml = zipfile.ZipFile(io.BytesIO(write_pptx(Presentation.create_new()))).read(
        "ppt/slideMasters/slideMaster1.xml"
    )
    if b"<p:bodyStyle><a:lvl1pPr" not in master_xml:
        pytest.skip("default master has no bodyStyle level 1")
    num = (
        '<p:sp><p:nvSpPr><p:cNvPr id="80" name="Num"/><p:cNvSpPr/><p:nvPr>'
        '<p:ph type="sldNum" sz="quarter" idx="12"/></p:nvPr></p:nvSpPr><p:spPr>'
        '<a:xfrm><a:off x="8610600" y="6356350"/><a:ext cx="2743200" cy="365125"/></a:xfrm>'
        '</p:spPr><p:txBody><a:bodyPr/><a:lstStyle/><a:p><a:fld id="{B6F15528-21DE-4FAA-801E-'
        '634DDDAF4B2B}" type="slidenum"><a:t>1</a:t></a:fld></a:p></p:txBody></p:sp>'
    )
    deck = _patched(
        {
            "ppt/slideMasters/slideMaster1.xml": lambda xml: master(xml).replace(
                "<p:bodyStyle><a:lvl1pPr><a:buFont", "<p:bodyStyle><a:lvl1pPr><a:buFont", 1
            ),
            "ppt/slides/slide1.xml": _add_to_tree(num),
        }
    )
    pres = read_pptx(io.BytesIO(deck))
    shape = next(s for s in pres.slides[0].shapes if s.name == "Num")
    bu = shape.text.paragraphs[0].props.get("bu") or {}
    assert bu.get("t") != "char"


def test_plain_table_grid_is_drawn_in_the_text_colour(qapp) -> None:
    from atboffice.modules.presentation.models.shape import Shape
    from atboffice.modules.presentation.views.shape_item import ShapeGraphicsItem

    tbl = {
        "cols": [100.0],
        "rows": [{"h": 40.0, "cells": [{"tx": None}]}],
    }
    shape = Shape(id="t", type="table", x=10, y=10, w=100, h=40, tbl=tbl)
    item = ShapeGraphicsItem(shape)
    img = QImage(140, 70, QImage.Format.Format_ARGB32)
    img.fill(QColor("#FFFFFF"))
    p = QPainter(img)
    p.translate(10, 10)
    item.paint(p, None, None)
    p.end()
    edge = [QColor(img.pixel(60, y)) for y in range(7, 14)]
    darkest = min(edge, key=lambda c: c.lightness())
    assert darkest.lightness() < 60  # black, not the old light grey grid


def _two_band_png() -> bytes:
    """A picture whose bottom quarter is a cyan band."""
    img = QImage(40, 40, QImage.Format.Format_ARGB32)
    img.fill(QColor("#FFFFFF"))
    p = QPainter(img)
    p.fillRect(0, 30, 40, 10, QColor("#00CCFF"))
    p.end()
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(buf.data())


def test_negative_fill_rect_pushes_the_picture_past_the_box(qapp) -> None:
    from atboffice.modules.presentation.views.background_renderer import paint_fill_rect

    def bottom_row(fill: Fill) -> QColor:
        img = QImage(100, 100, QImage.Format.Format_ARGB32)
        img.fill(QColor("#000000"))
        p = QPainter(img)
        paint_fill_rect(p, QRectF(0, 0, 100, 100), fill)
        p.end()
        return QColor(img.pixel(50, 97))

    data = _two_band_png()
    plain = Fill.image_fill("ppt/media/x.png", image_bytes=data)
    assert bottom_row(plain).name().upper() == "#00CCFF"
    # Half the box again past the bottom edge: the cyan bottom quarter is cut off.
    pushed = Fill.image_fill("ppt/media/x.png", image_bytes=data)
    pushed.fill_to_rect = (0.0, 0.0, 0.0, -0.5)
    assert bottom_row(pushed).name().upper() == "#FFFFFF"


def test_background_fill_rect_is_read_and_written(qapp) -> None:
    bg = (
        '<p:bg><p:bgPr><a:blipFill dpi="0" rotWithShape="1"><a:blip r:embed="rIdBg732"/>'
        '<a:srcRect/><a:stretch><a:fillRect t="-13000" b="-13000"/></a:stretch></a:blipFill>'
        "<a:effectLst/></p:bgPr></p:bg>"
    )
    rel = (
        '<Relationship Id="rIdBg732" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" '
        'Target="../media/bg732.png"/>'
    )
    deck = _patched(
        {
            "ppt/slides/slide1.xml": lambda xml: xml.replace("<p:cSld>", "<p:cSld>" + bg, 1),
            "ppt/slides/_rels/slide1.xml.rels": lambda xml: xml.replace(
                "</Relationships>", rel + "</Relationships>", 1
            ),
        },
        extra={"ppt/media/bg732.png": _two_band_png()},
    )
    pres = read_pptx(io.BytesIO(deck))
    assert pres.slides[0].bg.fill_to_rect == pytest.approx((0.0, -0.13, 0.0, -0.13))
    assert Fill.from_dict(pres.slides[0].bg.to_dict()).fill_to_rect == pytest.approx(
        (0.0, -0.13, 0.0, -0.13)
    )
    saved = zipfile.ZipFile(io.BytesIO(write_pptx(pres))).read("ppt/slides/slide1.xml").decode()
    assert 't="-13000" b="-13000"' in saved

    from atboffice.modules.presentation.io.xml_utils import fill_to_xml

    xml = fill_to_xml(pres.slides[0].bg, None, "rId9")
    assert '<a:fillRect l="0" t="-13000" r="0" b="-13000"/>' in xml
    plain = fill_to_xml(Fill.image_fill("ppt/media/x.png"), None, "rId9")
    assert "<a:stretch><a:fillRect/></a:stretch>" in plain
