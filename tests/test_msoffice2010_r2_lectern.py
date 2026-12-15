# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Lectern differences against PowerPoint 2010, round 2 (Epic #644).

Issue #645: ActiveX controls, scatter charts and SmartArt text colours.
"""

from __future__ import annotations

import io
import zipfile

from PySide6.QtCore import QBuffer, QIODevice, QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.presentation.chart.io import parse_chart_xml
from atboffice.modules.presentation.chart.painter import ChartPainter
from atboffice.modules.presentation.chart.renderers.scatter_bubble import AUTO_MARKERS
from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.io.pptx_shape_parser import (
    _apply_text_fill,
    smartart_text_fills,
)
from atboffice.modules.presentation.io.pptx_writer import write_pptx
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.vfs import etree as ET

NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
NS_P = "http://schemas.openxmlformats.org/presentationml/2006/main"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"
NS_C = "http://schemas.openxmlformats.org/drawingml/2006/chart"
NS_DGM = "http://schemas.openxmlformats.org/drawingml/2006/diagram"


def _png_bytes(color: str = "#C0C0C0") -> bytes:
    img = QImage(8, 4, QImage.Format.Format_ARGB32)
    img.fill(QColor(color))
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(buf.data())


# -- #645 P-01: ActiveX controls -------------------------------------------------------


def _control(name: str, rid: str, img_rid: str, x: int, y: int) -> str:
    return (
        f'<mc:AlternateContent xmlns:mc="{NS_MC}">'
        f'<mc:Choice xmlns:v="urn:schemas-microsoft-com:vml" Requires="v">'
        f'<p:control spid="1137" name="{name}" r:id="{rid}" imgW="1933560" imgH="514440"/>'
        f"</mc:Choice><mc:Fallback>"
        f'<p:control name="{name}" r:id="{rid}" imgW="1933560" imgH="514440"><p:pic>'
        f'<p:nvPicPr><p:cNvPr id="4" name="{name}"/><p:cNvPicPr/><p:nvPr/></p:nvPicPr>'
        f'<p:blipFill><a:blip r:embed="{img_rid}"/><a:stretch><a:fillRect/></a:stretch>'
        f"</p:blipFill><p:spPr><a:xfrm>"
        f'<a:off x="{x}" y="{y}"/><a:ext cx="1935024" cy="517317"/></a:xfrm>'
        f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr></p:pic></p:control>'
        f"</mc:Fallback></mc:AlternateContent>"
    )


def _pptx_with_controls() -> bytes:
    pres = Presentation.create_new()
    base = write_pptx(pres)
    src = zipfile.ZipFile(io.BytesIO(base))
    slide_name = next(n for n in src.namelist() if n.startswith("ppt/slides/slide"))
    rels_name = slide_name.replace("slides/", "slides/_rels/") + ".rels"
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as dst:
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename == slide_name:
                xml = data.decode("utf-8")
                controls = (
                    "<p:controls>"
                    + _control("CheckBox1", "rIdX1", "rIdI1", 1033464, 1192213)
                    + f'<p:control name="Bare" r:id="rIdX2" xmlns:p="{NS_P}"/>'
                    + "</p:controls>"
                )
                xml = xml.replace("</p:spTree>", "</p:spTree>" + controls, 1)
                data = xml.encode("utf-8")
            elif item.filename == rels_name:
                xml = data.decode("utf-8")
                rel = (
                    '<Relationship Id="rIdI1" Type="http://schemas.openxmlformats.org/'
                    'officeDocument/2006/relationships/image" Target="../media/ctl1.png"/>'
                )
                data = xml.replace("</Relationships>", rel + "</Relationships>").encode()
            elif item.filename == "[Content_Types].xml":
                xml = data.decode("utf-8")
                if 'Extension="png"' not in xml:
                    xml = xml.replace(
                        "<Default ",
                        '<Default Extension="png" ContentType="image/png"/><Default ',
                        1,
                    )
                data = xml.encode("utf-8")
            dst.writestr(item, data)
        dst.writestr("ppt/media/ctl1.png", _png_bytes())
    return out.getvalue()


def test_activex_control_shows_its_preview_picture(qapp) -> None:
    pres = read_pptx(_pptx_with_controls())
    pics = [s for s in pres.slides[0].shapes if s.name == "CheckBox1"]
    assert len(pics) == 1
    pic = pics[0]
    assert pic.type == "image"
    assert pic.media and pic.media.endswith("ctl1.png")
    assert abs(pic.x - 1033464 / 12700) < 0.5
    assert abs(pic.w - 1935024 / 12700) < 0.5
    # A control without a preview picture adds nothing.
    assert not [s for s in pres.slides[0].shapes if s.name == "Bare"]


def test_activex_preview_survives_a_save(qapp) -> None:
    pres = read_pptx(_pptx_with_controls())
    again = read_pptx(write_pptx(pres))
    assert [s.type for s in again.slides[0].shapes if s.name == "CheckBox1"] == ["image"]


# -- #645 P-02: scatter charts -----------------------------------------------------------


SCATTER_XML = f"""<c:chartSpace xmlns:c="{NS_C}" xmlns:a="{NS_A}"><c:chart>
<c:plotArea><c:layout/><c:scatterChart><c:scatterStyle val="lineMarker"/>
<c:varyColors val="0"/><c:ser><c:idx val="0"/><c:order val="0"/>
<c:tx><c:strRef><c:strCache><c:ptCount val="1"/><c:pt idx="0"><c:v>Sales</c:v></c:pt>
</c:strCache></c:strRef></c:tx>
<c:spPr><a:ln w="28575"><a:noFill/></a:ln></c:spPr>
<c:xVal><c:strRef><c:strCache><c:ptCount val="4"/>
<c:pt idx="0"><c:v>1st Qtr</c:v></c:pt><c:pt idx="1"><c:v>2nd Qtr</c:v></c:pt>
<c:pt idx="2"><c:v>3rd Qtr</c:v></c:pt><c:pt idx="3"><c:v>4th Qtr</c:v></c:pt>
</c:strCache></c:strRef></c:xVal>
<c:yVal><c:numRef><c:numCache><c:formatCode>General</c:formatCode><c:ptCount val="4"/>
<c:pt idx="0"><c:v>8.2</c:v></c:pt><c:pt idx="1"><c:v>3.2</c:v></c:pt>
<c:pt idx="2"><c:v>1.4</c:v></c:pt><c:pt idx="3"><c:v>1.2</c:v></c:pt>
</c:numCache></c:numRef></c:yVal><c:smooth val="0"/></c:ser>
<c:ser><c:idx val="1"/><c:order val="1"/>
<c:xVal><c:numRef><c:numCache><c:ptCount val="2"/>
<c:pt idx="0"><c:v>0.5</c:v></c:pt><c:pt idx="1"><c:v>2.5</c:v></c:pt>
</c:numCache></c:numRef></c:xVal>
<c:yVal><c:numLit><c:ptCount val="2"/>
<c:pt idx="0"><c:v>2</c:v></c:pt><c:pt idx="1"><c:v>4</c:v></c:pt>
</c:numLit></c:yVal><c:smooth val="1"/></c:ser>
<c:axId val="1"/><c:axId val="2"/></c:scatterChart>
<c:valAx><c:axId val="2"/><c:scaling><c:orientation val="minMax"/></c:scaling>
<c:delete val="0"/><c:axPos val="l"/><c:majorGridlines/><c:crossAx val="1"/></c:valAx>
<c:valAx><c:axId val="1"/><c:scaling><c:orientation val="minMax"/></c:scaling>
<c:delete val="0"/><c:axPos val="b"/><c:crossAx val="2"/></c:valAx>
</c:plotArea><c:legend><c:legendPos val="r"/></c:legend></c:chart></c:chartSpace>"""


def test_scatter_series_read_their_x_and_y_values() -> None:
    chart = parse_chart_xml(SCATTER_XML)
    assert chart.kind == "scatter"
    first, second = chart.series
    assert first.vals == [8.2, 3.2, 1.4, 1.2]
    # Text X values plot at 1, 2, 3, ... the way Office does.
    assert first.xs == [1.0, 2.0, 3.0, 4.0]
    assert first.line is None  # a:ln/a:noFill: markers only
    assert second.xs == [0.5, 2.5]
    assert second.vals == [2.0, 4.0]
    assert second.line == {"type": "solid"}
    assert second.smooth
    assert chart.grid_y


def test_scatter_points_only_round_trips() -> None:
    from atboffice.modules.presentation.chart.io import chart_to_xml

    chart = parse_chart_xml(SCATTER_XML)
    again = parse_chart_xml(chart_to_xml(chart))
    assert [s.line for s in again.series] == [None, {"type": "solid"}]
    assert again.series[0].vals == [8.2, 3.2, 1.4, 1.2]
    assert again.series[1].xs == [0.5, 2.5]


def test_scatter_draws_ticks_gridlines_and_diamonds(qapp) -> None:
    chart = parse_chart_xml(SCATTER_XML)
    chart.series = chart.series[:1]
    chart.legend = "none"
    chart.title = ""
    assert AUTO_MARKERS[0] == "diamond"
    img = QImage(400, 300, QImage.Format.Format_ARGB32)
    img.fill(QColor("#FFFFFF"))
    painter = QPainter(img)
    try:
        ChartPainter.paint_chart(painter, chart, QRectF(0, 0, 400, 300))
    finally:
        painter.end()

    def ink(x0: int, x1: int, y0: int, y1: int, test) -> int:
        return sum(1 for y in range(y0, y1) for x in range(x0, x1) if test(QColor(img.pixel(x, y))))

    # Y tick labels in the left margin and X tick labels under the plot.
    dark = lambda c: c.lightness() < 140  # noqa: E731
    assert ink(0, 40, 0, 270, dark) > 20
    assert ink(45, 400, 272, 300, dark) > 20
    # Horizontal gridlines across the plot (light grey rows).
    grey_rows = [
        y
        for y in range(10, 260)
        if sum(1 for x in range(120, 380) if 200 < QColor(img.pixel(x, y)).lightness() < 245) > 200
    ]
    assert len(grey_rows) >= 4
    # Series points are drawn in the series colour.
    blue = lambda c: c.blue() > 120 and c.red() < 140 and c.saturation() > 60  # noqa: E731
    assert ink(30, 400, 0, 290, blue) > 10


# -- #645 P-03: SmartArt text colour from the colors part ---------------------------------


def test_smartart_text_takes_the_colors_part_fill() -> None:
    data = ET.fromstring(
        f'<dgm:dataModel xmlns:dgm="{NS_DGM}"><dgm:ptLst>'
        '<dgm:pt modelId="{A}" type="pres"><dgm:prSet presStyleLbl="node1"'
        ' presStyleIdx="0" presStyleCnt="2"/></dgm:pt>'
        '<dgm:pt modelId="{B}" type="pres"><dgm:prSet presStyleLbl="node1"'
        ' presStyleIdx="1" presStyleCnt="2"/></dgm:pt>'
        '<dgm:pt modelId="{C}" type="node"/>'
        "</dgm:ptLst></dgm:dataModel>"
    )
    colors = ET.fromstring(
        f'<dgm:colorsDef xmlns:dgm="{NS_DGM}" xmlns:a="{NS_A}">'
        '<dgm:styleLbl name="node1"><dgm:txFillClrLst meth="cycle">'
        '<a:schemeClr val="dk2"/><a:schemeClr val="dk1"/></dgm:txFillClrLst></dgm:styleLbl>'
        "</dgm:colorsDef>"
    )
    fills = smartart_text_fills(data, colors)
    assert sorted(fills) == ["{A}", "{B}"]
    assert fills["{A}"].get("val") == "dk2"
    assert fills["{B}"].get("val") == "dk1"

    sp = ET.fromstring(
        f'<dsp:sp xmlns:dsp="http://schemas.microsoft.com/office/drawing/2008/diagram"'
        f' xmlns:a="{NS_A}" modelId="{{A}}"><dsp:style>'
        '<a:fontRef idx="minor"><a:schemeClr val="lt1"/></a:fontRef></dsp:style></dsp:sp>'
    )
    _apply_text_fill(sp, fills["{A}"])
    font_ref = sp.find(f".//{{{NS_A}}}fontRef")
    assert [c.get("val") for c in font_ref] == ["dk2"]
    # The colors part's own element is left in place.
    assert fills["{A}"].getparent() is not None
