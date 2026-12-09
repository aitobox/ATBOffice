# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Comprehensive tests for Issue #543: DrawingML geometries, fills, lines, effects & guides."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPen

from atboffice.drawing.dml import (
    PRESET_COLORS,
    DmlFill,
    parse_cust_geom,
    parse_fill,
    resolve_color,
)
from atboffice.drawing.dml_painter import (
    build_dml_pen,
    paint_blurred_path_effect,
    paint_dml_arrow_heads,
    paint_dml_fill,
    stroke_dml_path,
)
from atboffice.drawing.preset_geometries import OPEN_GEOMETRIES, create_preset_path
from atboffice.drawing.shape_style import (
    DmlLine,
    parse_effect_lst,
    parse_shape_geometry,
    resolve_shape_fill,
    resolve_shape_line,
)
from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.io.pptx_writer import write_pptx
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.shape import Fill, Line, Shadow, Shape
from atboffice.modules.presentation.models.slide import Slide
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.color_utils import parse_theme_xml
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.modules.spreadsheet.views.object_layer import (
    AnchorType,
    CellAnchorPoint,
    FloatingObject,
)
from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.models.document import Document, Paragraph
from atboffice.modules.writer.models.drawing import ShapeItem
from atboffice.vfs import etree as ET


def _tiny_png() -> bytes:
    img = QImage(4, 4, QImage.Format.Format_ARGB32)
    img.fill(QColor("#2288CC"))
    from PySide6.QtCore import QBuffer, QIODevice

    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(buf.data())


@pytest.mark.parametrize(
    "preset",
    [
        # Arrows
        "rightArrow",
        "leftArrow",
        "upArrow",
        "downArrow",
        "leftRightArrow",
        "upDownArrow",
        "quadArrow",
        "leftRightUpArrow",
        "bentArrow",
        "uturnArrow",
        "leftUpArrow",
        "bentUpArrow",
        "curvedRightArrow",
        "curvedLeftArrow",
        "curvedUpArrow",
        "curvedDownArrow",
        "stripedRightArrow",
        "notchedRightArrow",
        "homePlate",
        "chevron",
        "rightArrowCallout",
        "leftArrowCallout",
        "upArrowCallout",
        "downArrowCallout",
        "leftRightArrowCallout",
        "upDownArrowCallout",
        "quadArrowCallout",
        "circularArrow",
        "swooshArrow",
        # Corners
        "round1Rect",
        "round2SameRect",
        "round2DiagRect",
        "snip1Rect",
        "snip2SameRect",
        "snip2DiagRect",
        "snipRoundRect",
        # Basic
        "pentagon",
        "heptagon",
        "decagon",
        "dodecagon",
        "plus",
        "plaque",
        "bevel",
        "frame",
        "halfFrame",
        "corner",
        "diagStripe",
        "chord",
        "arc",
        "pie",
        "pieWedge",
        "blockArc",
        "donut",
        "noSmoking",
        "can",
        "cube",
        "foldedCorner",
        "smileyFace",
        "heart",
        "lightningBolt",
        "sun",
        "moon",
        "cloud",
        "teardrop",
        "funnel",
        "gear6",
        "gear9",
        "mathPlus",
        "mathMinus",
        "mathMultiply",
        "mathDivide",
        "mathEqual",
        "mathNotEqual",
        "irregularSeal1",
        "irregularSeal2",
        # Brackets / braces
        "leftBracket",
        "rightBracket",
        "bracketPair",
        "leftBrace",
        "rightBrace",
        "bracePair",
        # Callouts
        "wedgeRectCallout",
        "wedgeRoundRectCallout",
        "wedgeEllipseCallout",
        "cloudCallout",
        "borderCallout1",
        "borderCallout2",
        "borderCallout3",
        "accentCallout1",
        "accentCallout2",
        "accentCallout3",
        "callout1",
        "callout2",
        "callout3",
        "accentBorderCallout1",
        "accentBorderCallout2",
        "accentBorderCallout3",
        # Flowcharts
        "flowChartPredefinedProcess",
        "flowChartInternalStorage",
        "flowChartDocument",
        "flowChartMultidocument",
        "flowChartPreparation",
        "flowChartManualInput",
        "flowChartManualOperation",
        "flowChartConnector",
        "flowChartOffpageConnector",
        "flowChartPunchedCard",
        "flowChartPunchedTape",
        "flowChartSummingJunction",
        "flowChartOr",
        "flowChartCollate",
        "flowChartSort",
        "flowChartExtract",
        "flowChartMerge",
        "flowChartOnlineStorage",
        "flowChartDelay",
        "flowChartMagneticTape",
        "flowChartMagneticDisk",
        "flowChartMagneticDrum",
        "flowChartDisplay",
        # Banners / ribbons / scrolls / waves
        "ribbon",
        "ribbon2",
        "ellipseRibbon",
        "ellipseRibbon2",
        "verticalScroll",
        "horizontalScroll",
        "wave",
        "doubleWave",
        "leftRightRibbon",
    ],
)
def test_all_ecma376_preset_geometries_non_fallback(preset: str) -> None:
    rect_path = create_preset_path("rect", 120.0, 80.0)
    path = create_preset_path(preset, 120.0, 80.0)
    assert not path.isEmpty()
    assert path != rect_path


def test_open_geometries_includes_brackets_and_line_callouts() -> None:
    for name in ("leftBracket", "bracePair", "arc", "callout1", "accentCallout3", "bentConnector2"):
        assert name in OPEN_GEOMETRIES


def test_140_preset_colors_and_hsl_clr() -> None:
    assert len(PRESET_COLORS) >= 140
    for sample in ("aliceBlue", "dkBlue", "ltSteelBlue", "medVioletRed", "yellowGreen"):
        assert sample in PRESET_COLORS

    el = ET.fromstring(
        '<a:hslClr xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'hue="0" sat="100000" lum="50000"><a:alpha val="50000"/></a:hslClr>'
    )
    resolved = resolve_color(el, {})
    assert resolved is not None
    assert resolved[0] == "#FF0000"
    assert resolved[1] == pytest.approx(0.5)


def test_gradients_blip_fill_and_theme_fill_style_lst() -> None:
    sp_pr = ET.fromstring(
        '<a:spPr xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        "<a:gradFill><a:gsLst>"
        '<a:gs pos="0"><a:prstClr val="crimson"/></a:gs>'
        '<a:gs pos="100000"><a:prstClr val="dkBlue"/></a:gs>'
        '</a:gsLst><a:path path="circle">'
        '<a:fillToRect l="50000" t="50000" r="50000" b="50000"/></a:path>'
        "</a:gradFill></a:spPr>"
    )
    fill = parse_fill(sp_pr, {})
    assert fill is not None
    assert fill.kind == "gradient"
    assert fill.grad_type == "circle"
    assert fill.fill_to_rect == pytest.approx((0.5, 0.5, 0.5, 0.5))

    png = _tiny_png()
    blip_sp = ET.fromstring(
        '<a:spPr xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<a:blipFill><a:blip r:embed="rId5"/><a:tile/></a:blipFill></a:spPr>'
    )
    bfill = parse_fill(blip_sp, {}, media_resolver=lambda rid: png if rid == "rId5" else None)
    assert bfill is not None
    assert bfill.kind == "blip"
    assert bfill.blip_tile is True
    assert bfill.image_bytes == png

    theme_xml = (
        b'<a:theme xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
        b'<a:themeElements><a:clrScheme name="T"/>'
        b"<a:fmtScheme><a:fillStyleLst>"
        b"<a:gradFill><a:gsLst>"
        b'<a:gs pos="0"><a:schemeClr val="phClr"><a:tint val="50000"/></a:schemeClr></a:gs>'
        b'<a:gs pos="100000"><a:schemeClr val="phClr"/></a:gs>'
        b'</a:gsLst><a:lin ang="5400000"/></a:gradFill>'
        b"</a:fillStyleLst><a:lnStyleLst/><a:effectStyleLst/><a:bgFillStyleLst/></a:fmtScheme>"
        b"</a:themeElements></a:theme>"
    )
    parsed_theme = parse_theme_xml(theme_xml)
    style_el = ET.fromstring(
        '<wps:style xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape" '
        'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
        '<a:fillRef idx="1"><a:schemeClr val="accent1"/></a:fillRef>'
        "</wps:style>"
    )
    th_fill = resolve_shape_fill(
        None, style_el, parsed_theme["scheme"], theme_fmt=parsed_theme["fmt_scheme"]
    )
    assert th_fill.kind == "gradient"
    assert len(th_fill.stops) == 2
    assert th_fill.angle == pytest.approx(90.0)


def test_cust_geom_guide_formulas_evaluated() -> None:
    cust = ET.fromstring(
        '<a:custGeom xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
        '<a:avLst><a:gd name="adj" fmla="val 25000"/></a:avLst>'
        "<a:gdLst>"
        '<a:gd name="dx" fmla="*/ w adj 100000"/>'
        '<a:gd name="rx" fmla="+- w 0 dx"/>'
        "</a:gdLst>"
        '<a:pathLst><a:path w="200" h="100">'
        '<a:moveTo><a:pt x="dx" y="0"/></a:moveTo>'
        '<a:lnTo><a:pt x="rx" y="0"/></a:lnTo>'
        '<a:lnTo><a:pt x="w" y="h"/></a:lnTo>'
        '<a:lnTo><a:pt x="0" y="h"/></a:lnTo>'
        "<a:close/>"
        "</a:path></a:pathLst></a:custGeom>"
    )
    parsed = parse_cust_geom(cust)
    assert parsed is not None
    cmds = parsed["paths"][0]["cmds"]
    assert cmds[0] == ["M", 50.0, 0.0]
    assert cmds[1] == ["L", 150.0, 0.0]
    assert cmds[2] == ["L", 200.0, 100.0]

    sp_pr = ET.Element("{http://schemas.openxmlformats.org/drawingml/2006/main}spPr")
    sp_pr.append(cust)
    geom, _adj, cp = parse_shape_geometry(sp_pr)
    assert geom == "custom"
    assert cp is not None


def test_line_styles_and_effect_lst() -> None:
    sp_pr = ET.fromstring(
        '<a:spPr xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
        '<a:ln w="38100" cap="rnd" cmpd="dbl">'
        '<a:solidFill><a:prstClr val="navy"/></a:solidFill>'
        '<a:custDash><a:ds d="400000" sp="200000"/></a:custDash>'
        "<a:round/>"
        '<a:headEnd type="oval" w="lg" len="sm"/>'
        '<a:tailEnd type="stealth" w="med" len="lg"/>'
        "</a:ln>"
        "<a:effectLst>"
        '<a:outerShdw blurRad="38100" dist="50800" dir="2700000">'
        '<a:srgbClr val="112233"><a:alpha val="40000"/></a:srgbClr>'
        "</a:outerShdw>"
        '<a:glow rad="63500"><a:prstClr val="gold"><a:alpha val="60000"/></a:prstClr></a:glow>'
        "</a:effectLst>"
        "</a:spPr>"
    )
    line = resolve_shape_line(sp_pr, None, {})
    assert line.visible is True
    assert line.cap == "rnd"
    assert line.join == "round"
    assert line.cmpd == "dbl"
    assert line.custom_dash == [4.0, 2.0]
    assert line.head == {"type": "oval", "w": "lg", "len": "sm"}
    assert line.tail == {"type": "stealth", "w": "med", "len": "lg"}

    eff = parse_effect_lst(sp_pr, {})
    assert eff is not None
    assert eff.outer_shadow is not None
    assert eff.outer_shadow["blur"] == pytest.approx(3.0)
    assert eff.glow is not None
    assert eff.glow["rad"] == pytest.approx(5.0)
    assert eff.glow["color"] == "#FFD700"


def test_shared_dml_painter_renders_fills_compound_arrows_and_glow(qapp) -> None:
    img = QImage(160, 120, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.white)
    p = QPainter(img)
    rect = QRectF(20.0, 20.0, 120.0, 80.0)
    path = create_preset_path("chevron", rect.width(), rect.height()).translated(rect.topLeft())
    paint_blurred_path_effect(p, path, QColor(255, 200, 0, 140), 4.0, expand_px=3.0)
    fill = DmlFill(
        kind="gradient",
        stops=[(0.0, "#FF0000", 1.0), (1.0, "#0000FF", 1.0)],
        grad_type="shape",
        fill_to_rect=(0.5, 0.5, 0.5, 0.5),
    )
    paint_dml_fill(p, path, rect, fill)
    pen = build_dml_pen(QColor("#112233"), 4.0, custom_dash=[3.0, 2.0], cap="rnd", join="round")
    stroke_dml_path(p, path, pen, cmpd="dbl")
    line_path = create_preset_path("line", 100.0, 20.0).translated(20.0, 90.0)
    paint_dml_arrow_heads(
        p,
        line_path,
        QPen(QColor("#000000"), 2.0),
        {"type": "diamond", "w": "med", "len": "med"},
        {"type": "stealth", "w": "lg", "len": "lg"},
    )
    p.end()
    # Verify non-blank pixels inside rendered region
    assert img.pixelColor(80, 60) != QColor(Qt.GlobalColor.white)


def test_ooxml_roundtrip_quire_ledger_lectern(tmp_path: Path) -> None:
    # 1. Quire DOCX round-trip
    doc = Document()
    sh = ShapeItem(
        id=1,
        name="Stage4Shape",
        width=120.0,
        height=80.0,
        geometry="chevron",
        fill=DmlFill(
            kind="gradient",
            stops=[(0.0, "#AA1122", 1.0), (1.0, "#1122AA", 0.8)],
            grad_type="circle",
            fill_to_rect=(0.5, 0.5, 0.5, 0.5),
        ),
        line=DmlLine(
            visible=True,
            color="#334455",
            width=2.0,
            cap="rnd",
            join="round",
            cmpd="dbl",
            custom_dash=[3.0, 1.5],
        ),
        raw_data={"glow": {"rad": 4.0, "color": "#FFCC00", "alpha": 0.7}},
    )
    doc.main.blocks.append(Paragraph(runs=[sh]))
    docx_path = tmp_path / "shape_stage4.docx"
    write_docx(doc, docx_path)
    doc2 = read_docx(docx_path)
    sh2 = next(r for b in doc2.blocks for r in getattr(b, "runs", []) if isinstance(r, ShapeItem))
    assert sh2.geometry == "chevron"
    assert sh2.fill.kind == "gradient"
    assert sh2.fill.grad_type == "circle"
    assert sh2.line.cap == "rnd"
    assert sh2.line.join == "round"
    assert sh2.line.cmpd == "dbl"
    assert sh2.line.custom_dash == [3.0, 1.5]
    assert sh2.raw_data.get("glow", {}).get("color") == "#FFCC00"

    # 2. Ledger XLSX round-trip
    wb = WorkbookModel()
    ws = wb.active_sheet
    fobj = FloatingObject(
        id=10,
        name="LedgerStage4",
        kind="rect",
        anchor_type=AnchorType.TWO_CELL,
        from_point=CellAnchorPoint(col=1, row=1),
        to_point=CellAnchorPoint(col=4, row=6),
        geometry="homePlate",
        fill_type="gradient",
        gradient_stops=[(0.0, "#FF8800", 1.0), (1.0, "#0088FF", 1.0)],
        gradient_type="rect",
        gradient_fill_to_rect=(0.0, 0.0, 1.0, 1.0),
        line_visible=True,
        line_color="#102030",
        line_width=2.5,
        line_cap="rnd",
        line_join="bevel",
        line_cmpd="dbl",
        line_custom_dash=[4.0, 2.0],
        head_end="oval",
        head_end_spec={"type": "oval", "w": "lg", "len": "sm"},
        glow={"rad": 3.5, "color": "#00CCFF", "alpha": 0.5},
    )
    ws.drawings.append(fobj)
    xlsx_path = tmp_path / "shape_stage4.xlsx"
    write_xlsx(wb, xlsx_path)
    wb2 = read_xlsx(xlsx_path)
    fobj2 = wb2.active_sheet.drawings[0]
    assert fobj2.geometry == "homePlate"
    assert fobj2.gradient_type == "rect"
    assert fobj2.line_cap == "rnd"
    assert fobj2.line_join == "bevel"
    assert fobj2.line_cmpd == "dbl"
    assert fobj2.line_custom_dash == [4.0, 2.0]
    assert fobj2.head_end_spec == {"type": "oval", "w": "lg", "len": "sm"}
    assert fobj2.glow is not None and fobj2.glow["color"] == "#00CCFF"

    # 3. Lectern PPTX round-trip
    pres = Presentation()
    slide = Slide(id="s1")
    lshape = Shape(
        id="sp1",
        name="LecternStage4",
        geom="wedgeRoundRectCallout",
        x=50,
        y=50,
        w=160,
        h=90,
        adj={"adj1": -15000.0, "adj2": 55000.0},
        fill=Fill.gradient(
            [{"p": 0.0, "c": "#123456", "a": 1.0}, {"p": 1.0, "c": "#654321", "a": 1.0}],
            path="shape",
            fill_to_rect=(0.5, 0.5, 0.5, 0.5),
        ),
        line=Line(
            type="solid",
            color="#223344",
            width=2.0,
            custom_dash=[5.0, 2.0],
            cap="rnd",
            join="round",
            cmpd="dbl",
        ),
        shadow=Shadow(blur=4.0, dist=3.0, alpha=0.4, color="#111111", angle=45.0),
        glow={"rad": 5.0, "color": "#FFAA00", "alpha": 0.6},
    )
    slide.shapes.append(lshape)
    pres.slides.append(slide)
    pptx_path = tmp_path / "shape_stage4.pptx"
    write_pptx(pres, pptx_path)
    pres2 = read_pptx(pptx_path)
    ls2 = pres2.slides[0].shapes[0]
    assert ls2.geom == "wedgeRoundRectCallout"
    assert ls2.adj == {"adj1": -15000.0, "adj2": 55000.0}
    assert ls2.fill.type == "grad"
    assert ls2.fill.path == "shape"
    assert ls2.line.cap == "rnd"
    assert ls2.line.join == "round"
    assert ls2.line.cmpd == "dbl"
    assert ls2.line.custom_dash == [5.0, 2.0]
    assert ls2.glow is not None and ls2.glow["color"] == "#FFAA00"
