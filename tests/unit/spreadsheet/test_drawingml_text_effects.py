# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""DrawingML text effects in Ledger left from #750 (#772).

WordArt fills and outlines, a group's glow, and the chart title's shadow and
underline.
"""

from __future__ import annotations

import io
import zipfile

from PySide6.QtCore import QRect
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.presentation.chart.io import parse_chart_xml
from atboffice.modules.spreadsheet.io.xlsx_drawing_shapes import (
    DrawingContext,
    parse_shape_element,
)
from atboffice.vfs import etree as ET

NS = (
    'xmlns:xdr="http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing" '
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
)
THEME = {"accent2": "#C0504D", "accent4": "#8064A2", "dk1": "#000000", "lt1": "#FFFFFF"}


def _ctx() -> DrawingContext:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("dummy.txt", b"ok")
    return DrawingContext(
        zip_file=zipfile.ZipFile(io.BytesIO(buf.getvalue())), rels={}, theme=THEME
    )


def _sp(rpr_body: str, text: str = "WordArt") -> str:
    return (
        f"<xdr:sp {NS}><xdr:nvSpPr><xdr:cNvPr id='2' name='T'/><xdr:cNvSpPr txBox='1'/>"
        "</xdr:nvSpPr><xdr:spPr><a:xfrm><a:off x='0' y='0'/><a:ext cx='1905000' cy='571500'/>"
        "</a:xfrm><a:prstGeom prst='rect'><a:avLst/></a:prstGeom><a:noFill/></xdr:spPr>"
        "<xdr:txBody><a:bodyPr/><a:p><a:pPr algn='ctr'/><a:r>"
        f"<a:rPr sz='3600' b='1'>{rpr_body}</a:rPr><a:t>{text}</a:t></a:r></a:p></xdr:txBody>"
        "</xdr:sp>"
    )


GRADIENT_RUN = (
    "<a:ln w='12700'><a:solidFill><a:srgbClr val='8E69B8'/></a:solidFill></a:ln>"
    "<a:gradFill><a:gsLst><a:gs pos='0'><a:srgbClr val='FF0000'/></a:gs>"
    "<a:gs pos='100000'><a:srgbClr val='0000FF'/></a:gs></a:gsLst>"
    "<a:lin ang='0' scaled='0'/></a:gradFill>"
    "<a:effectLst><a:glow rad='63500'><a:srgbClr val='FFFF00'/></a:glow></a:effectLst>"
)


def test_wordart_gradient_outline_and_glow_are_read() -> None:
    obj = parse_shape_element(ET.fromstring(_sp(GRADIENT_RUN)), _ctx())
    assert obj is not None and obj.text == "WordArt"
    eff = obj.text_effects
    assert eff is not None
    assert eff["fill"].kind == "gradient" and len(eff["fill"].stops) == 2
    assert eff["line"]["color"].upper() == "#8E69B8"
    assert eff["line"]["width"] > 0
    assert eff["glow"]["color"].upper() == "#FFFF00"


def test_plain_solid_text_has_no_effects() -> None:
    plain = "<a:solidFill><a:srgbClr val='000000'/></a:solidFill>"
    obj = parse_shape_element(ET.fromstring(_sp(plain)), _ctx())
    assert obj is not None and obj.text_effects is None


def _paint(obj, w: int = 300, h: int = 90) -> QImage:
    from atboffice.modules.spreadsheet.views.object_layer import SpreadsheetObjectLayer

    img = QImage(w, h, QImage.Format.Format_ARGB32)
    img.fill(QColor("white"))
    p = QPainter(img)
    SpreadsheetObjectLayer._paint_object_text(p, obj, QRect(0, 0, w, h))
    p.end()
    return img


def _count(img: QImage, pred) -> int:
    return sum(
        1
        for y in range(0, img.height(), 1)
        for x in range(0, img.width(), 1)
        if pred(img.pixelColor(x, y))
    )


def test_wordart_text_is_filled_with_its_gradient(qapp) -> None:
    obj = parse_shape_element(ET.fromstring(_sp(GRADIENT_RUN)), _ctx())
    img = _paint(obj)
    reddish = _count(img, lambda c: c.red() > 150 and c.blue() < 120 and c.green() < 120)
    bluish = _count(img, lambda c: c.blue() > 150 and c.red() < 120 and c.green() < 120)
    glow = _count(img, lambda c: c.red() > 200 and c.green() > 200 and c.blue() < 150)
    assert reddish > 20 and bluish > 20 and glow > 20
    # plain black text is not drawn on top
    assert _count(img, lambda c: c.lightness() < 20) == 0


def test_group_glow_is_read_and_painted_round_the_members(qapp) -> None:
    from atboffice.modules.spreadsheet.views.object_painting import group_outline

    group_xml = (
        f"<xdr:grpSp {NS}><xdr:nvGrpSpPr><xdr:cNvPr id='3' name='G'/><xdr:cNvGrpSpPr/>"
        "</xdr:nvGrpSpPr><xdr:grpSpPr><a:xfrm><a:off x='0' y='0'/><a:ext cx='952500' "
        "cy='476250'/><a:chOff x='0' y='0'/><a:chExt cx='952500' cy='476250'/></a:xfrm>"
        "<a:effectLst><a:glow rad='127000'><a:schemeClr val='accent4'/></a:glow></a:effectLst>"
        "</xdr:grpSpPr><xdr:sp><xdr:nvSpPr><xdr:cNvPr id='4' name='R'/><xdr:cNvSpPr/>"
        "</xdr:nvSpPr><xdr:spPr><a:xfrm><a:off x='0' y='0'/><a:ext cx='952500' cy='476250'/>"
        "</a:xfrm><a:prstGeom prst='rect'><a:avLst/></a:prstGeom><a:solidFill>"
        "<a:srgbClr val='404040'/></a:solidFill></xdr:spPr></xdr:sp></xdr:grpSp>"
    )
    group = parse_shape_element(ET.fromstring(group_xml), _ctx())
    assert group is not None and group.kind == "group"
    assert group.glow is not None and group.glow["color"].upper() == "#8064A2"
    outline = group_outline(group, QRect(20, 20, 100, 50))
    assert outline.boundingRect().toRect() == QRect(20, 20, 100, 50)


CHART_TITLE = """<c:chartSpace xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart"
 xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><c:chart><c:title><c:tx>
<c:rich><a:bodyPr/><a:p><a:r><a:rPr sz="1800" b="1" u="sng"><a:solidFill>
<a:srgbClr val="1F497D"/></a:solidFill><a:effectLst><a:outerShdw blurRad="38100"
 dist="38100" dir="2700000"><a:srgbClr val="000000"><a:alpha val="43137"/></a:srgbClr>
</a:outerShdw></a:effectLst></a:rPr><a:t>Sales</a:t></a:r></a:p></c:rich></c:tx>
<c:overlay val="0"/></c:title><c:plotArea><c:barChart><c:barDir val="col"/>
<c:ser><c:idx val="0"/><c:order val="0"/><c:val><c:numLit><c:ptCount val="1"/>
<c:pt idx="0"><c:v>1</c:v></c:pt></c:numLit></c:val></c:ser></c:barChart></c:plotArea>
</c:chart></c:chartSpace>"""


def test_chart_title_underline_and_shadow_are_read_and_drawn(qapp) -> None:
    from PySide6.QtCore import QRectF

    from atboffice.modules.presentation.chart.painter import ChartPainter

    chart = parse_chart_xml(CHART_TITLE)
    assert chart.title == "Sales"
    assert chart.title_tx.get("u") is True
    shadow = chart.title_tx["shadow"]
    assert shadow["dx"] > 0 and shadow["dy"] > 0 and 0.3 < shadow["alpha"] < 0.5

    def render(c) -> QImage:
        img = QImage(400, 300, QImage.Format.Format_ARGB32)
        img.fill(QColor("white"))
        p = QPainter(img)
        ChartPainter.paint_chart(p, c, QRectF(0, 0, 400, 300))
        p.end()
        return img

    with_fx = render(chart)
    chart.title_tx.pop("shadow")
    chart.title_tx["u"] = False
    plain = render(chart)
    band = QRect(0, 0, 400, 50)
    differ = sum(
        1
        for y in range(band.top(), band.bottom())
        for x in range(band.left(), band.right())
        if with_fx.pixelColor(x, y) != plain.pixelColor(x, y)
    )
    assert differ > 50
