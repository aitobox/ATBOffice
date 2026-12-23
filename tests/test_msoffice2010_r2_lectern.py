# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Lectern differences against PowerPoint 2010, round 2 (Epic #644).

Issue #645: ActiveX controls, scatter charts and SmartArt text colours.
Issue #646: background references, layout decorations, capitals and gradient text.
Issue #654: bullet numbering schemes, Wingdings bullets and single-column text.
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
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


# -- #646: backgrounds, layout decorations, caps and gradient text --------------------


def _patch_pptx(base: bytes, edits: dict[str, object]) -> bytes:
    """Rewrite named parts of a package; each edit maps the part's text to new text."""
    src = zipfile.ZipFile(io.BytesIO(base))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as dst:
        for item in src.infolist():
            data = src.read(item.filename)
            edit = edits.get(item.filename)
            if callable(edit):
                data = edit(data.decode("utf-8")).encode("utf-8")
            dst.writestr(item, data)
    return out.getvalue()


def _deco(name: str, sp_id: int) -> str:
    return (
        f'<p:sp><p:nvSpPr><p:cNvPr id="{sp_id}" name="{name}"/><p:cNvSpPr/><p:nvPr/>'
        f'</p:nvSpPr><p:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="9144000" cy="457200"/>'
        f'</a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom>'
        f'<a:solidFill><a:srgbClr val="1F497D"/></a:solidFill></p:spPr></p:sp>'
    )


def _add_to_tree(name: str, sp_id: int):
    return lambda xml: xml.replace("</p:spTree>", _deco(name, sp_id) + "</p:spTree>", 1)


def test_background_reference_takes_the_theme_background_fill(qapp) -> None:
    grad = (
        '<a:gradFill rotWithShape="1"><a:gsLst>'
        '<a:gs pos="0"><a:schemeClr val="phClr"><a:tint val="40000"/></a:schemeClr></a:gs>'
        '<a:gs pos="100000"><a:schemeClr val="phClr"><a:shade val="60000"/></a:schemeClr></a:gs>'
        '</a:gsLst><a:lin ang="5400000" scaled="0"/></a:gradFill>'
    )

    def theme(xml: str) -> str:
        start = xml.index("<a:bgFillStyleLst>") + len("<a:bgFillStyleLst>")
        first_end = xml.index("</a:solidFill>", start) + len("</a:solidFill>")
        return xml[:first_end] + grad + xml[first_end:]

    def master(xml: str) -> str:
        start = xml.index("<p:bg>")
        end = xml.index("</p:bg>") + len("</p:bg>")
        ref = '<p:bg><p:bgRef idx="1002"><a:schemeClr val="accent2"/></p:bgRef></p:bg>'
        return xml[:start] + ref + xml[end:]

    data = _patch_pptx(
        write_pptx(Presentation.create_new()),
        {"ppt/theme/theme1.xml": theme, "ppt/slideMasters/slideMaster1.xml": master},
    )
    bg = read_pptx(data).slides[0].bg
    assert bg is not None
    assert bg.type == "grad"
    assert len(bg.stops) == 2


def test_layout_decorations_belong_to_the_slides_using_that_layout(qapp) -> None:
    def no_master(xml: str) -> str:
        xml = xml.replace("<p:sldLayout ", '<p:sldLayout showMasterSp="0" ', 1)
        return _add_to_tree("TitleOnlyBand", 90)(xml)

    data = _patch_pptx(
        write_pptx(Presentation.create_new()),
        {
            "ppt/slideMasters/slideMaster1.xml": _add_to_tree("MasterLogo", 91),
            "ppt/slideLayouts/slideLayout1.xml": _add_to_tree("TitleSlideBar", 92),
            "ppt/slideLayouts/slideLayout2.xml": no_master,
            "ppt/slides/_rels/slide1.xml.rels": lambda x: x.replace(
                "slideLayout1.xml", "slideLayout2.xml"
            ),
        },
    )
    pres = read_pptx(data)
    slide = pres.slides[0]
    assert [s.name for s in slide.layout_decos] == ["TitleOnlyBand"]
    assert slide.layout_hides_master is True
    design = pres.designs[slide.design_id]
    names = {s.name for s in design.decorations}
    assert "MasterLogo" in names
    # Another layout's shapes no longer leak onto every slide of the master.
    assert "TitleSlideBar" not in names

    again = read_pptx(write_pptx(pres))
    assert again.slides[0].layout_hides_master is True


def _slide_with_run(r_pr: str) -> bytes:
    def slide(xml: str) -> str:
        body = (
            '<p:sp><p:nvSpPr><p:cNvPr id="50" name="Words"/><p:cNvSpPr txBox="1"/><p:nvPr/>'
            '</p:nvSpPr><p:spPr><a:xfrm><a:off x="457200" y="457200"/>'
            '<a:ext cx="4572000" cy="914400"/></a:xfrm>'
            '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>'
            "<p:txBody><a:bodyPr/><a:lstStyle/><a:p><a:r>"
            f"{r_pr}<a:t>Quarterly Review</a:t></a:r></a:p></p:txBody></p:sp>"
        )
        return xml.replace("</p:spTree>", body + "</p:spTree>", 1)

    return _patch_pptx(write_pptx(Presentation.create_new()), {"ppt/slides/slide1.xml": slide})


def _words_run(pres: Presentation):
    shape = next(s for s in pres.slides[0].shapes if s.name == "Words")
    return shape.text.paragraphs[0].runs[0]


GRAD_RPR = (
    '<a:rPr lang="en-US" sz="4000" cap="all"><a:gradFill><a:gsLst>'
    '<a:gs pos="0"><a:srgbClr val="FF0000"/></a:gs>'
    '<a:gs pos="50000"><a:srgbClr val="00FF00"/></a:gs>'
    '<a:gs pos="100000"><a:srgbClr val="0000FF"/></a:gs>'
    '</a:gsLst><a:lin ang="0" scaled="0"/></a:gradFill></a:rPr>'
)


def test_run_caps_and_gradient_fill_are_read(qapp) -> None:
    run = _words_run(read_pptx(_slide_with_run(GRAD_RPR)))
    assert run.cap == "all"
    assert run.grad is not None
    assert [c for _p, c in run.grad["stops"]] == ["#FF0000", "#00FF00", "#0000FF"]
    assert run.grad["ang"] == 0.0
    # Plain-colour readers get the middle stop.
    assert run.color == "#00FF00"


def test_run_caps_and_gradient_fill_round_trip(qapp) -> None:
    pres = read_pptx(_slide_with_run(GRAD_RPR))
    again = _words_run(read_pptx(write_pptx(pres)))
    assert again.cap == "all"
    assert again.grad is not None
    assert [c for _p, c in again.grad["stops"]] == ["#FF0000", "#00FF00", "#0000FF"]
    # Small caps too, and an explicit "none" stays.
    small = _words_run(read_pptx(_slide_with_run('<a:rPr lang="en-US" cap="small"/>')))
    assert small.cap == "small"


def test_inherited_caps_apply_unless_the_run_says_none(qapp) -> None:
    def slide(cap_attr: str) -> bytes:
        def edit(xml: str) -> str:
            body = (
                '<p:sp><p:nvSpPr><p:cNvPr id="50" name="Words"/><p:cNvSpPr txBox="1"/>'
                '<p:nvPr/></p:nvSpPr><p:spPr><a:xfrm><a:off x="0" y="0"/>'
                '<a:ext cx="4572000" cy="914400"/></a:xfrm>'
                '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>'
                '<p:txBody><a:bodyPr/><a:lstStyle><a:lvl1pPr><a:defRPr cap="all"/>'
                f'</a:lvl1pPr></a:lstStyle><a:p><a:r><a:rPr lang="en-US"{cap_attr}/>'
                "<a:t>agenda</a:t></a:r></a:p></p:txBody></p:sp>"
            )
            return xml.replace("</p:spTree>", body + "</p:spTree>", 1)

        return _patch_pptx(write_pptx(Presentation.create_new()), {"ppt/slides/slide1.xml": edit})

    assert _words_run(read_pptx(slide(""))).cap == "all"
    assert _words_run(read_pptx(slide(' cap="none"'))).cap == "none"


def test_caps_and_gradient_show_in_the_text_view(qapp) -> None:
    from PySide6.QtGui import QFont, QGradient

    from atboffice.modules.presentation.views.text_editor import _apply_run_cap_and_grad

    run = _words_run(read_pptx(_slide_with_run(GRAD_RPR)))
    from PySide6.QtGui import QTextCharFormat

    fmt = QTextCharFormat()
    _apply_run_cap_and_grad(fmt, run, lambda c: QColor(c))
    assert fmt.fontCapitalization() == QFont.Capitalization.AllUppercase
    brush = fmt.foreground()
    assert brush.gradient() is not None
    assert brush.gradient().type() == QGradient.Type.LinearGradient
    stops = [s[1].name().upper() for s in brush.gradient().stops()]
    assert stops == ["#FF0000", "#00FF00", "#0000FF"]


# -- #654 P-07 / P-08: bullet numbering and text columns ---------------------------------


def test_every_autonumber_suffix_is_formatted() -> None:
    from atboffice.modules.presentation.views.text_editor import format_bullet_number

    assert format_bullet_number(3, "romanUcParenBoth") == "(III)"
    assert format_bullet_number(4, "romanLcParenBoth") == "(iv)"
    assert format_bullet_number(2, "alphaUcParenR") == "B)"
    assert format_bullet_number(12, "arabicPlain") == "12"
    assert format_bullet_number(3, "circleNumDbPlain") == "③"
    assert format_bullet_number(3, "arabicDbPeriod") == "３．"


def test_numbering_restarts_when_scheme_or_start_changes() -> None:
    from atboffice.modules.presentation.models.text import Paragraph, TextRun
    from atboffice.modules.presentation.views.text_editor import compute_paragraph_prefixes

    def para(scheme: str, start: int = 1) -> Paragraph:
        bu = {"t": "auto", "scheme": scheme, "start": start}
        return Paragraph(level=0, props={"bu": bu}, runs=[TextRun(text="x")])

    paras = [para("arabicPeriod"), para("arabicPeriod"), para("alphaUcPeriod")]
    paras += [para("alphaUcPeriod"), para("alphaUcPeriod", 5)]
    prefixes = [text for _t, text in compute_paragraph_prefixes(paras)]
    assert prefixes == ["1.", "2.", "A.", "B.", "E."]


def test_wingdings_bullet_shows_its_glyph_not_the_letter() -> None:
    from atboffice.modules.presentation.io.pptx_text_parser import _bullet_char

    p_pr = ET.fromstring(
        b'<a:pPr xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
        b'<a:buFont typeface="Wingdings"/><a:buChar char="q"/></a:pPr>'
    )
    assert _bullet_char(p_pr, p_pr[1]) == "❑"
    plain = ET.fromstring(
        b'<a:pPr xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
        b'<a:buFont typeface="Arial"/><a:buChar char="q"/></a:pPr>'
    )
    assert _bullet_char(plain, plain[1]) == "q"


def test_single_column_slide_text_ignores_a_two_column_layout() -> None:
    from pathlib import Path

    path = Path(__file__).parent / "docs" / "powerpoint" / "pptx" / "libreoffice__tdf140852.pptx"
    pres = read_pptx(path)
    body = next(s.text for s in pres.slides[0].shapes if s.text and s.text.plain_text.strip())
    assert body.cols == 1 and body.has_explicit_cols
    # saved with numCol="1", so PowerPoint does not take the layout's two columns
    buf = io.BytesIO()
    write_pptx(pres, buf)
    with zipfile.ZipFile(io.BytesIO(buf.getvalue())) as z:
        slide = z.read("ppt/slides/slide1.xml").decode()
    assert 'numCol="1"' in slide
    again = read_pptx(buf.getvalue())
    body2 = next(s.text for s in again.slides[0].shapes if s.text and s.text.plain_text.strip())
    assert body2.cols == 1


# -- #655 P-14: table rows keep the height of their text ---------------------------------


def test_empty_table_row_is_as_tall_as_its_end_of_paragraph_font() -> None:
    from atboffice.modules.presentation.io.pptx_shape_parser import _grow_rows_to_fit_text
    from atboffice.modules.presentation.models.text import Paragraph, TextBody, TextRun

    def cell(paragraph: Paragraph) -> dict:
        return {"tx": TextBody(paragraphs=[paragraph])}

    rows = [
        {"h": 10.0, "cells": [cell(Paragraph(runs=[TextRun(text="Name", size=18.0)]))]},
        # tdf144092: the empty row's only size is on its endParaRPr (40 pt)
        {"h": 10.0, "cells": [cell(Paragraph(runs=[], end_props={"sz": 40.0}))]},
        {"h": 80.0, "cells": [cell(Paragraph(runs=[TextRun(text="Tall", size=12.0)]))]},
    ]
    _grow_rows_to_fit_text(rows, {0: {"sz": 18.0}}, {})
    assert rows[0]["h"] == pytest.approx(18 * 1.2 + 7.2)
    assert rows[1]["h"] == pytest.approx(40 * 1.2 + 7.2)
    assert rows[2]["h"] == 80.0  # a row stored taller than its text keeps its height


def test_end_of_paragraph_font_size_is_read() -> None:
    from atboffice.modules.presentation.io.pptx_text_parser import PptxTextParserMixin

    p_elem = ET.fromstring(
        b'<a:p xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
        b'<a:endParaRPr lang="en-US" sz="4000"/></a:p>'
    )
    para = PptxTextParserMixin._parse_paragraph(PptxTextParserMixin(), p_elem)
    assert para.end_props == {"sz": 40.0}


# ----------------------------------------------------------------------------
# Issue #723: a layout's clrMapOvr decides the scheme colour of its background
# (Bug571679_Brownbag.pptx: bgRef bg2 with bg2 -> dk2 is dark brown, not beige)
# ----------------------------------------------------------------------------

_BROWNBAG = (
    Path(__file__).parent
    / "docs/full_corpus/full_corpus/powerpoint/openxml-sdk__9046d9ac166e__Bug571679_Brownbag.pptx"
)


def _is_dark_brown(color: QColor) -> bool:
    return color.lightness() < 110 and color.red() > color.blue()


def test_background_scheme_token_honours_slide_colour_map_override(qapp) -> None:
    from atboffice.modules.presentation.models.shape import Fill
    from atboffice.modules.presentation.models.slide import Slide
    from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity

    pres = Presentation()
    design = pres.get_design_for_slide(None)
    design.colors.dk2 = "#775F55"
    design.colors.lt2 = "#EBDDC3"
    slide = Slide(id="s1", bg=Fill(type="solid", color="bg2"))
    slide.clr_map_ovr = {"bg1": "dk1", "tx1": "lt1", "bg2": "dk2", "tx2": "lt2"}
    pres.slides = [slide]

    img = render_slide_high_fidelity(slide=slide, presentation=pres, width=160, height=90)
    assert img.pixelColor(80, 45).name().upper() == "#775F55"

    slide.clr_map_ovr = {}
    img = render_slide_high_fidelity(slide=slide, presentation=pres, width=160, height=90)
    assert img.pixelColor(80, 45).name().upper() == "#EBDDC3"


def test_resolve_fill_color_uses_master_colour_map(qapp) -> None:
    from atboffice.modules.presentation.views.background_renderer import resolve_fill_color

    design = Presentation().get_design_for_slide(None)
    design.colors.dk1 = "#101010"
    design.colors.lt1 = "#FAFAFA"
    design.clr_map = {"bg1": "dk1", "tx1": "lt1"}
    assert resolve_fill_color("bg1", design).name().upper() == "#101010"
    assert resolve_fill_color("bg1", design, clr_map_ovr={"bg1": "lt1"}).name().upper() == (
        "#FAFAFA"
    )
    assert resolve_fill_color("bg2", None, clr_map_ovr={"bg2": "dk2"}).name().upper() == ("#1E1E1E")


@pytest.mark.skipif(not _BROWNBAG.exists(), reason="full corpus not checked out")
def test_brownbag_title_slide_background_is_dark_brown(qapp) -> None:
    from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity

    pres = read_pptx(_BROWNBAG)
    slide = pres.slides[0]
    img = render_slide_high_fidelity(slide=slide, presentation=pres, width=320, height=240)
    assert _is_dark_brown(img.pixelColor(8, 120)), img.pixelColor(8, 120).name()


# ----------------------------------------------------------------------------
# Issue #724: picture-filled text, white glyph outlines, nested group geometry
# ----------------------------------------------------------------------------

_A = "http://schemas.openxmlformats.org/drawingml/2006/main"


def _two_band_png() -> bytes:
    img = QImage(4, 10, QImage.Format.Format_ARGB32)
    for y in range(10):
        for x in range(4):
            img.setPixelColor(x, y, QColor("#FFD700" if y < 5 else "#8B6508"))
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(buf.data())


def test_picture_filled_text_becomes_gradient_from_the_picture(qapp) -> None:
    from atboffice.modules.presentation.io.text_picture_fill import picture_text_gradient

    grad = picture_text_gradient(_two_band_png())
    assert grad is not None and grad["ang"] == 90.0
    first, last = QColor(grad["stops"][0][1]), QColor(grad["stops"][-1][1])
    assert first.name().upper() == "#FFD700"
    assert last.name().upper() == "#8B6508"
    assert picture_text_gradient(b"not an image") is None
    assert picture_text_gradient(None) is None


def test_run_reads_picture_fill_and_outline(qapp) -> None:
    from atboffice.modules.presentation.io.pptx_text_parser import PptxTextParserMixin
    from atboffice.modules.presentation.io.pptx_theme_parser import PptxThemeParserMixin
    from atboffice.vfs.opc import Relationship

    class _Parser(PptxTextParserMixin, PptxThemeParserMixin):
        def _read_media_part(self, part_path: str) -> bytes | None:
            return _two_band_png() if part_path == "ppt/media/image7.png" else None

    r_elem = ET.fromstring(
        f'<a:r xmlns:a="{_A}" xmlns:r="http://schemas.openxmlformats.org/officeDocument/'
        '2006/relationships"><a:rPr lang="zh-CN" sz="3200">'
        '<a:ln w="50800"><a:solidFill><a:srgbClr val="FFFFFF"/></a:solidFill></a:ln>'
        '<a:blipFill><a:blip r:embed="rId7"/><a:stretch><a:fillRect/></a:stretch></a:blipFill>'
        "</a:rPr><a:t>中秋快乐</a:t></a:r>".encode()
    )
    rels = {"rId7": Relationship(id="rId7", type="image", target="../media/image7.png")}
    run = _Parser()._parse_run(r_elem, default_color="#000000", rel_map=rels)
    assert run.grad is not None
    assert QColor(run.grad["stops"][0][1]).name().upper() == "#FFD700"
    assert run.color != "#000000"  # legible on a dark slide, not the black default
    assert run.outline == {"w": 4.0, "color": "#FFFFFF"}


def test_run_outline_round_trips(tmp_path) -> None:
    from atboffice.modules.presentation.models.shape import Shape
    from atboffice.modules.presentation.models.slide import Slide
    from atboffice.modules.presentation.models.text import Paragraph, TextBody, TextRun

    run = TextRun(text="幼", size=60.0, color="#F05745", outline={"w": 4.0, "color": "#FFFFFF"})
    shape = Shape(id="t1", type="text", x=10, y=10, w=200, h=100)
    shape.text = TextBody(paragraphs=[Paragraph(runs=[run])])
    pres = Presentation()
    pres.slides = [Slide(id="s1", shapes=[shape])]
    target = tmp_path / "outline.pptx"
    write_pptx(pres, target)
    xml = zipfile.ZipFile(target).read("ppt/slides/slide1.xml").decode()
    assert '<a:ln w="50800"><a:solidFill><a:srgbClr val="FFFFFF"/>' in xml
    assert xml.index("<a:ln ") < xml.index('<a:solidFill><a:srgbClr val="F05745"')
    back = read_pptx(target).slides[0].shapes[0].text.paragraphs[0].runs[0]
    assert back.outline == {"w": 4.0, "color": "#FFFFFF"}
    assert TextRun.from_dict(run.to_dict()).outline == run.outline


def test_editor_draws_run_outline(qapp) -> None:
    from PySide6.QtGui import QTextCharFormat

    from atboffice.modules.presentation.models.text import TextRun
    from atboffice.modules.presentation.views.text_editor import (
        _apply_run_cap_and_grad,
        _outline_from_prop,
        resolve_color,
    )

    fmt = QTextCharFormat()
    run = TextRun(text="x", outline={"w": 4.0, "color": "#FFFFFF"})
    _apply_run_cap_and_grad(fmt, run, resolve_color)
    assert fmt.textOutline().color().name().upper() == "#FFFFFF"
    assert fmt.textOutline().widthF() > 0
    assert _outline_from_prop(fmt) == run.outline


def test_nested_group_members_follow_the_outer_group_transform(tmp_path) -> None:
    """A group inside a moved group: its members move with it (red 中秋 title)."""
    from atboffice.modules.presentation.models.slide import Slide

    pres = Presentation()
    pres.slides = [Slide(id="s1")]
    target = tmp_path / "groups.pptx"
    write_pptx(pres, target)

    def sp(sid: int, x: int, y: int) -> str:
        return (
            f'<p:sp><p:nvSpPr><p:cNvPr id="{sid}" name="r{sid}"/><p:cNvSpPr/><p:nvPr/>'
            f'</p:nvSpPr><p:spPr><a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="100" cy="100"/>'
            '</a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr></p:sp>'
        )

    # Outer group moves its child space by (+12700, -127000) EMU = (+1 pt, -10 pt).
    # Inner group maps child units 0..100 onto 127000 EMU (10 pt).
    group = (
        '<p:grpSp><p:nvGrpSpPr><p:cNvPr id="90" name="outer"/><p:cNvGrpSpPr/><p:nvPr/>'
        '</p:nvGrpSpPr><p:grpSpPr><a:xfrm><a:off x="1282700" y="1143000"/>'
        '<a:ext cx="1270000" cy="1270000"/><a:chOff x="1270000" y="1270000"/>'
        '<a:chExt cx="1270000" cy="1270000"/></a:xfrm></p:grpSpPr>'
        '<p:grpSp><p:nvGrpSpPr><p:cNvPr id="91" name="inner"/><p:cNvGrpSpPr/><p:nvPr/>'
        '</p:nvGrpSpPr><p:grpSpPr><a:xfrm><a:off x="1270000" y="1270000"/>'
        '<a:ext cx="127000" cy="127000"/><a:chOff x="0" y="0"/>'
        '<a:chExt cx="100" cy="100"/></a:xfrm></p:grpSpPr>'
        f"{sp(92, 0, 0)}</p:grpSp></p:grpSp>"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(target) as src, zipfile.ZipFile(buf, "w") as dst:
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename == "ppt/slides/slide1.xml":
                data = data.replace(b"</p:spTree>", group.encode() + b"</p:spTree>")
            dst.writestr(item, data)
    target.write_bytes(buf.getvalue())

    outer = read_pptx(target).slides[0].shapes[-1]
    inner = outer.kids[0]
    leaf = inner.kids[0]
    assert (inner.x, inner.y) == pytest.approx((101.0, 90.0))
    assert (leaf.x, leaf.y) == pytest.approx((inner.x, inner.y))
    assert (leaf.w, leaf.h) == pytest.approx((10.0, 10.0))


# ----------------------------------------------------------------------------
# Issue #728: connectors follow their stored adj guides; Information button icon
# ----------------------------------------------------------------------------

_CONNECTORS = (
    Path(__file__).parent / "docs/full_corpus/full_corpus/powerpoint/"
    "libreoffice__5fc388e7ef4f__tdf165180_standardConnectorsISO29500.potx"
)


def _path_points(path) -> list[tuple[float, float]]:
    return [
        (round(path.elementAt(i).x, 3), round(path.elementAt(i).y, 3))
        for i in range(path.elementCount())
    ]


def test_bent_connectors_place_their_elbows_from_adj(qapp) -> None:
    from atboffice.drawing.preset_geometries import create_preset_path

    # adj1 = 100000 puts the elbow on the end point (Qt drops the repeated point).
    assert _path_points(create_preset_path("bentConnector3", 100, 50, {"adj1": 100000})) == [
        (0, 0),
        (100, 0),
        (100, 50),
    ]
    assert _path_points(
        create_preset_path("bentConnector4", 100, 50, {"adj1": 25000, "adj2": 150000})
    ) == [(0, 0), (25, 0), (25, 75), (100, 75), (100, 50)]
    # Guides outside 0..100000 take the route outside the box, around the shapes.
    five = create_preset_path(
        "bentConnector5", 100, 50, {"adj1": -20000, "adj2": 50000, "adj3": 120000}
    )
    assert _path_points(five) == [
        (0, 0),
        (-20, 0),
        (-20, 25),
        (120, 25),
        (120, 50),
        (100, 50),
    ]
    # Without adj the elbow sits in the middle, as before.
    assert _path_points(create_preset_path("bentConnector3", 100, 50))[1] == (50, 0)


@pytest.mark.skipif(not _CONNECTORS.exists(), reason="full corpus not checked out")
def test_connector_deck_keeps_its_routes_outside_the_shapes(qapp) -> None:
    from atboffice.drawing.preset_geometries import create_preset_path

    slide = read_pptx(_CONNECTORS).slides[0]
    conns = {sh.name: sh for sh in slide.shapes if sh.is_connector}
    loop = next(sh for name, sh in conns.items() if name.endswith(" 11"))
    path = create_preset_path(loop.geom, loop.w, loop.h, loop.adj)
    bounds = path.boundingRect()
    # adj1 = -25170 and adj3 = 115810: the route leaves the box on both sides.
    assert bounds.left() < -0.2 * loop.w
    assert bounds.right() > 1.1 * loop.w


def test_information_action_button_draws_its_i_glyph(qapp) -> None:
    from atboffice.drawing.preset_geometries.action_buttons import (
        action_button_icon,
        shade_color,
    )
    from atboffice.modules.presentation.models.shape import Fill, Line, Shape
    from atboffice.modules.presentation.models.slide import Slide
    from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity

    parts = action_button_icon("actionButtonInformation", 80, 80)
    assert [mode for _path, mode in parts] == ["darken", "lightenLess"]
    circle, letter = parts[0][0], parts[1][0]
    assert circle.boundingRect().contains(letter.boundingRect())
    assert action_button_icon("actionButtonBlank", 80, 80) == []
    assert shade_color(QColor("#5B9BD5"), "darken").lightness() < QColor("#5B9BD5").lightness()

    pres = Presentation()
    button = Shape(
        id="b1",
        type="shape",
        geom="actionButtonInformation",
        x=40,
        y=20,
        w=80,
        h=80,
        fill=Fill(type="solid", color="#5B9BD5"),
        line=Line(type="solid", color="#41719C", width=1.0),
    )
    slide = Slide(id="s1", shapes=[button])
    pres.slides = [slide]
    img = render_slide_high_fidelity(
        slide=slide, presentation=pres, width=int(pres.w), height=int(pres.h)
    )
    corner = img.pixelColor(44, 24)
    ring = img.pixelColor(80, 30)  # the dark circle around the letter
    stem = img.pixelColor(80, 70)  # the light stem of the "i"
    assert corner.name().upper() == "#5B9BD5"
    assert ring.lightness() < corner.lightness()
    assert stem.lightness() > corner.lightness()


# ----------------------------------------------------------------------------
# Issue #729: default tab stops, one-glyph bullets, centred unwrapped text
# ----------------------------------------------------------------------------

_PPT_CORPUS = Path(__file__).parent / "docs/full_corpus/full_corpus/powerpoint"
_DEFTAB = _PPT_CORPUS / "libreoffice__64ada23dae5b__tdf96389_deftabstopISO29500.potx"


def _dark_columns(img: QImage, y0: int, y1: int) -> list[int]:
    return [
        x
        for x in range(img.width())
        if any(img.pixelColor(x, y).lightness() < 100 for y in range(y0, y1))
    ]


def test_default_tab_stop_follows_def_tab_sz(qapp) -> None:
    from PySide6.QtGui import QTextDocument

    from atboffice.modules.presentation.models.text import Paragraph
    from atboffice.modules.presentation.views.text_editor import (
        DEFAULT_TAB_STOP_PT,
        apply_default_tab_stop,
        default_tab_stop,
    )

    assert DEFAULT_TAB_STOP_PT == 72.0
    assert default_tab_stop([Paragraph(props={"defTabSz": 108.5})]) == 108.5
    assert default_tab_stop([Paragraph(props={"defTabSz": 0})]) == 72.0
    doc = QTextDocument()
    apply_default_tab_stop(doc, [])
    assert doc.defaultTextOption().tabStopDistance() == 72.0


def test_def_tab_sz_is_parsed_and_written() -> None:
    from atboffice.modules.presentation.io.writer_text import paragraph_to_xml
    from atboffice.modules.presentation.models.text import Paragraph, Run

    xml = paragraph_to_xml(Paragraph(runs=[Run(text="a")], props={"defTabSz": 84.0}))
    assert 'defTabSz="1066800"' in xml


@pytest.mark.skipif(not _DEFTAB.exists(), reason="full corpus not checked out")
def test_tabs_keep_text_on_one_line_at_72pt_stops(qapp) -> None:
    from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity

    pres = read_pptx(_DEFTAB)
    para = pres.slides[0].shapes[0].text.paragraphs[0]
    assert para.props.get("defTabSz") == pytest.approx(72.0)
    img = render_slide_high_fidelity(slide=pres.slides[0], presentation=pres, width=960, height=540)
    cols = _dark_columns(img, 128, 152)
    # "XXX" at the left inset, then twelve 72 pt tabs put "YYY" at 864 pt.
    assert cols and cols[0] < 20
    assert any(860 <= x <= 880 for x in cols)
    assert not _dark_columns(img, 155, 175)  # nothing wrapped onto a second line


def test_only_the_first_bullet_character_is_drawn() -> None:
    from atboffice.modules.presentation.io.writer_text import bullet_to_xml
    from atboffice.modules.presentation.models.text import Paragraph
    from atboffice.modules.presentation.views.text_editor import (
        bullet_glyph,
        compute_paragraph_prefixes,
    )

    assert bullet_glyph("••") == "•"
    assert bullet_glyph("") == ""
    paras = [Paragraph(props={"bu": {"t": "char", "ch": "••"}})]
    assert compute_paragraph_prefixes(paras) == [("char", "•")]
    # The file's own text is kept on save.
    assert 'char="••"' in bullet_to_xml({"t": "char", "ch": "••"})


def test_unwrapped_centred_text_overflows_both_sides_of_its_shape(qapp) -> None:
    from atboffice.modules.presentation.models.shape import Fill, Line, Shape
    from atboffice.modules.presentation.models.slide import Slide
    from atboffice.modules.presentation.models.text import TextBody
    from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity

    body = TextBody.from_text("Awesome text in center", anchor="ctr", wrap=False)
    for para in body.paragraphs:
        para.props["algn"] = "ctr"
        for run in para.runs:
            run.size = 18.0
            run.color = "#000000"
    oval = Shape(
        id="o1",
        type="shape",
        geom="ellipse",
        x=200,
        y=100,
        w=60,
        h=200,
        fill=Fill.none(),
        line=Line.none(),
        text=body,
    )
    pres = Presentation()
    slide = Slide(id="s1", shapes=[oval])
    pres.slides = [slide]
    img = render_slide_high_fidelity(
        slide=slide, presentation=pres, width=int(pres.w), height=int(pres.h)
    )
    cols = _dark_columns(img, 185, 215)
    assert cols
    middle = (cols[0] + cols[-1]) / 2.0
    assert middle == pytest.approx(230.0, abs=4.0)
    assert cols[0] < 200 and cols[-1] > 260


# ----------------------------------------------------------------------------
# Issue #730: a:lin angles, vertical CJK punctuation, glyphs wider than the box
# ----------------------------------------------------------------------------


def test_linear_gradient_line_uses_drawingml_angles() -> None:
    from atboffice.modules.presentation.views.background_renderer import linear_gradient_line

    rect = QRectF(0, 0, 100, 200)
    p1, p2 = linear_gradient_line(rect, 90.0)  # a:lin ang="5400000": top to bottom
    assert (p1.x(), p1.y(), p2.x(), p2.y()) == pytest.approx((50, 0, 50, 200))
    p1, p2 = linear_gradient_line(rect, 0.0)  # left to right
    assert (p1.x(), p1.y(), p2.x(), p2.y()) == pytest.approx((0, 100, 100, 100))
    p1, p2 = linear_gradient_line(rect, 135.0)  # top-right towards bottom-left
    assert p1.x() > p2.x() and p1.y() < p2.y()


def test_vertical_gradient_fill_runs_top_to_bottom(qapp) -> None:
    from atboffice.modules.presentation.models.shape import Fill
    from atboffice.modules.presentation.views.background_renderer import paint_fill_rect

    fill = Fill.gradient(
        [{"p": 0.0, "c": "#FF8000", "a": 1.0}, {"p": 1.0, "c": "#A00000", "a": 1.0}], angle=90.0
    )
    img = QImage(40, 100, QImage.Format.Format_ARGB32)
    img.fill(QColor("white"))
    painter = QPainter(img)
    paint_fill_rect(painter, QRectF(0, 0, 40, 100), fill)
    painter.end()
    top, bottom = img.pixelColor(20, 1), img.pixelColor(20, 98)
    left, right = img.pixelColor(1, 50), img.pixelColor(38, 50)
    assert top.green() > 100 and bottom.green() < 20
    assert left.name() == right.name()


def test_vertical_text_uses_vertical_bracket_and_quote_forms(qapp) -> None:
    from PySide6.QtGui import QFont

    from atboffice.modules.presentation.views.vertical_text import vertical_glyph

    font = QFont()
    assert vertical_glyph("中", font) == ("中", False)
    assert vertical_glyph("【", font) in (("︻", False), ("【", True))
    assert vertical_glyph("”", font) in (("﹂", False), ("”", True))
    assert vertical_glyph("～", font) == ("～", True)


def _glyph_box_render(algn: str) -> tuple[QImage, float, float]:
    from atboffice.modules.presentation.models.shape import Fill, Line, Shape
    from atboffice.modules.presentation.models.slide import Slide
    from atboffice.modules.presentation.models.text import TextBody
    from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity

    body = TextBody.from_text("目", wrap=True)
    for para in body.paragraphs:
        para.props["algn"] = algn
        for run in para.runs:
            run.size = 88.0
            run.color = "#000000"
    box = Shape(
        id="t1",
        type="text",
        geom="rect",
        x=100,
        y=100,
        w=64.7,
        h=114,
        fill=Fill.none(),
        line=Line.none(),
        text=body,
    )
    pres = Presentation()
    slide = Slide(id="s1", shapes=[box])
    pres.slides = [slide]
    img = render_slide_high_fidelity(
        slide=slide, presentation=pres, width=int(pres.w), height=int(pres.h)
    )
    return img, box.x, box.x + box.w


def test_a_glyph_wider_than_its_text_box_is_not_cut(qapp) -> None:
    img, left, right = _glyph_box_render("l")
    cols = _dark_columns(img, 110, 200)
    assert cols and cols[-1] > right + 5  # spills past the right edge


def test_a_centred_glyph_wider_than_its_box_spills_on_both_sides(qapp) -> None:
    img, left, right = _glyph_box_render("ctr")
    cols = _dark_columns(img, 110, 200)
    # It runs out of the 7.2 pt insets on both sides, centred on the box.
    assert cols[0] < left + 7.2 and cols[-1] > right - 7.2
    assert (cols[0] + cols[-1]) / 2.0 == pytest.approx((left + right) / 2.0, abs=3.0)
