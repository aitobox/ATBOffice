# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Tests for TASK-BFC-06 (SmartArt drawing XML, 3D extrusion) and TASK-BFC-05 (chart theming)."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication

from atboffice.drawing.dml_painter import blur_qimage
from atboffice.drawing.preset_geometries import create_preset_path
from atboffice.drawing.scene3d import extrusion_vector, scene3d_transform
from atboffice.modules.presentation.chart.io import parse_chart_xml
from atboffice.modules.presentation.chart.model import ChartData
from atboffice.modules.presentation.chart.painter import ChartPainter
from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.views.shape_item import ShapeGraphicsItem
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity

_NS_P = "http://schemas.openxmlformats.org/presentationml/2006/main"
_NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
_NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_NS_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
_NS_DGM = "http://schemas.openxmlformats.org/drawingml/2006/diagram"
_NS_DSP = "http://schemas.microsoft.com/office/drawing/2008/diagram"
_NS_C = "http://schemas.openxmlformats.org/drawingml/2006/chart"
_REL_OD = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_CT_PREFIX = "application/vnd.openxmlformats-officedocument"

_THEME_XML = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<a:theme xmlns:a="{_NS_A}" name="Office Theme">
  <a:themeElements>
    <a:clrScheme name="Office">
      <a:dk1><a:srgbClr val="000000"/></a:dk1>
      <a:lt1><a:srgbClr val="FFFFFF"/></a:lt1>
      <a:dk2><a:srgbClr val="44546A"/></a:dk2>
      <a:lt2><a:srgbClr val="E7E6E6"/></a:lt2>
      <a:accent1><a:srgbClr val="4472C4"/></a:accent1>
      <a:accent2><a:srgbClr val="ED7D31"/></a:accent2>
      <a:accent3><a:srgbClr val="70AD47"/></a:accent3>
      <a:accent4><a:srgbClr val="FFC000"/></a:accent4>
      <a:accent5><a:srgbClr val="5B9BD5"/></a:accent5>
      <a:accent6><a:srgbClr val="A5A5A5"/></a:accent6>
      <a:hlink><a:srgbClr val="0563C1"/></a:hlink>
      <a:folHlink><a:srgbClr val="954F72"/></a:folHlink>
    </a:clrScheme>
    <a:fontScheme name="Office">
      <a:majorFont>
        <a:latin typeface="Calibri Light"/><a:ea typeface=""/><a:cs typeface=""/>
      </a:majorFont>
      <a:minorFont>
        <a:latin typeface="Calibri"/><a:ea typeface=""/><a:cs typeface=""/>
      </a:minorFont>
    </a:fontScheme>
    <a:fmtScheme name="Office">
      <a:fillStyleLst>
        <a:solidFill><a:schemeClr val="phClr"/></a:solidFill>
        <a:solidFill><a:schemeClr val="phClr"/></a:solidFill>
        <a:solidFill><a:schemeClr val="phClr"/></a:solidFill>
      </a:fillStyleLst>
      <a:lnStyleLst>
        <a:ln w="9525"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln>
        <a:ln w="12700"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln>
      </a:lnStyleLst>
      <a:effectStyleLst><a:effectStyle><a:effectLst/></a:effectStyle></a:effectStyleLst>
      <a:bgFillStyleLst>
        <a:solidFill><a:schemeClr val="phClr"/></a:solidFill>
      </a:bgFillStyleLst>
    </a:fmtScheme>
  </a:themeElements>
</a:theme>"""


def _build_minimal_pptx(
    path: Path,
    slide_xml: str,
    *,
    slide_rels: str = "",
    extra_parts: dict[str, str] | None = None,
) -> Path:
    """Create a valid minimal PPTX package on disk for testing."""
    overrides = [
        f'<Override PartName="/ppt/presentation.xml" '
        f'ContentType="{_CT_PREFIX}.presentationml.presentation.main+xml"/>',
        f'<Override PartName="/ppt/slides/slide1.xml" '
        f'ContentType="{_CT_PREFIX}.presentationml.slide+xml"/>',
        f'<Override PartName="/ppt/slideLayouts/slideLayout1.xml" '
        f'ContentType="{_CT_PREFIX}.presentationml.slideLayout+xml"/>',
        f'<Override PartName="/ppt/slideMasters/slideMaster1.xml" '
        f'ContentType="{_CT_PREFIX}.presentationml.slideMaster+xml"/>',
        f'<Override PartName="/ppt/theme/theme1.xml" ContentType="{_CT_PREFIX}.theme+xml"/>',
    ]
    for part_name in extra_parts or {}:
        if "drawing" in part_name:
            ct = "application/vnd.ms-office.drawingml.diagramDrawing+xml"
        elif "data" in part_name:
            ct = f"{_CT_PREFIX}.drawingml.diagramData+xml"
        elif "layout" in part_name:
            ct = f"{_CT_PREFIX}.drawingml.diagramLayout+xml"
        else:
            ct = "application/xml"
        overrides.append(f'<Override PartName="/{part_name}" ContentType="{ct}"/>')

    rel_ct = "application/vnd.openxmlformats-package.relationships+xml"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            f'<Default Extension="rels" ContentType="{rel_ct}"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            f"{''.join(overrides)}</Types>",
        )
        z.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<Relationships xmlns="{_NS_REL}">'
            f'<Relationship Id="rId1" Type="{_REL_OD}/officeDocument" '
            'Target="ppt/presentation.xml"/>'
            "</Relationships>",
        )
        z.writestr(
            "ppt/_rels/presentation.xml.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<Relationships xmlns="{_NS_REL}">'
            f'<Relationship Id="rId1" Type="{_REL_OD}/slideMaster" '
            'Target="slideMasters/slideMaster1.xml"/>'
            f'<Relationship Id="rId2" Type="{_REL_OD}/slide" Target="slides/slide1.xml"/>'
            f'<Relationship Id="rId3" Type="{_REL_OD}/theme" Target="theme/theme1.xml"/>'
            "</Relationships>",
        )
        z.writestr(
            "ppt/presentation.xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<p:presentation xmlns:p="{_NS_P}" xmlns:r="{_NS_R}">'
            '<p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst>'
            '<p:sldIdLst><p:sldId id="256" r:id="rId2"/></p:sldIdLst>'
            '<p:sldSz cx="9144000" cy="6858000"/>'
            "</p:presentation>",
        )
        z.writestr(
            "ppt/slideMasters/_rels/slideMaster1.xml.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<Relationships xmlns="{_NS_REL}">'
            f'<Relationship Id="rId1" Type="{_REL_OD}/slideLayout" '
            'Target="../slideLayouts/slideLayout1.xml"/>'
            f'<Relationship Id="rId2" Type="{_REL_OD}/theme" Target="../theme/theme1.xml"/>'
            "</Relationships>",
        )
        z.writestr(
            "ppt/slideMasters/slideMaster1.xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<p:sldMaster xmlns:p="{_NS_P}" xmlns:a="{_NS_A}" xmlns:r="{_NS_R}">'
            '<p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/>'
            "<p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/></p:spTree></p:cSld>"
            '<p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" '
            'accent1="accent1" accent2="accent2" accent3="accent3" '
            'accent4="accent4" accent5="accent5" accent6="accent6"/>'
            '<p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="rId1"/></p:sldLayoutIdLst>'
            "</p:sldMaster>",
        )
        z.writestr(
            "ppt/slideLayouts/_rels/slideLayout1.xml.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<Relationships xmlns="{_NS_REL}">'
            f'<Relationship Id="rId1" Type="{_REL_OD}/slideMaster" '
            'Target="../slideMasters/slideMaster1.xml"/>'
            "</Relationships>",
        )
        z.writestr(
            "ppt/slideLayouts/slideLayout1.xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<p:sldLayout xmlns:p="{_NS_P}" xmlns:a="{_NS_A}">'
            '<p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/>'
            "<p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/></p:spTree></p:cSld>"
            "</p:sldLayout>",
        )
        z.writestr("ppt/theme/theme1.xml", _THEME_XML)
        z.writestr(
            "ppt/slides/_rels/slide1.xml.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<Relationships xmlns="{_NS_REL}">'
            f'<Relationship Id="rId1" Type="{_REL_OD}/slideLayout" '
            'Target="../slideLayouts/slideLayout1.xml"/>'
            f"{slide_rels}</Relationships>",
        )
        z.writestr("ppt/slides/slide1.xml", slide_xml)
        for name, content in (extra_parts or {}).items():
            z.writestr(name, content)
    return path


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication(["-platform", "offscreen"])
    return app


class TestSmartArtDrawingAndLayouts:
    """SmartArt drawing*.xml fallback shapes, pie half-circle, and Office layout aliases."""

    def test_pie_half_circle_uses_end_angle(self) -> None:
        # adj1=90deg (5400000), adj2=270deg (16200000) -> left half-circle (x <= w/2)
        path = create_preset_path("pie", 100.0, 100.0, {"adj1": 5400000.0, "adj2": 16200000.0})
        assert path.contains(QPointF(15.0, 50.0))
        assert not path.contains(QPointF(85.0, 50.0))

    def test_smartart_drawing_xml_shapes_and_txxfrm_preserved(self, tmp_path: Path, qapp) -> None:
        slide_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<p:sld xmlns:p="{_NS_P}" xmlns:a="{_NS_A}" xmlns:r="{_NS_R}">'
            "<p:cSld><p:spTree>"
            '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
            "<p:grpSpPr/><p:graphicFrame>"
            '<p:nvGraphicFramePr><p:cNvPr id="13" name="Diagram 12"/>'
            "<p:cNvGraphicFramePr/><p:nvPr/></p:nvGraphicFramePr>"
            '<p:xfrm><a:off x="635000" y="1270000"/><a:ext cx="5080000" cy="2032000"/></p:xfrm>'
            '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/diagram">'
            f'<dgm:relIds xmlns:dgm="{_NS_DGM}" r:dm="rId2" r:lo="rId3"/>'
            "</a:graphicData></a:graphic></p:graphicFrame></p:spTree></p:cSld></p:sld>"
        )
        lo_uid = "urn:microsoft.com/office/officeart/2005/8/layout/target3"
        data_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<dgm:dataModel xmlns:dgm="{_NS_DGM}" xmlns:a="{_NS_A}">'
            "<dgm:ptLst>"
            f'<dgm:pt modelId="doc" type="doc"><dgm:prSet loTypeId="{lo_uid}"/></dgm:pt>'
            '<dgm:pt modelId="n1"><dgm:t><a:bodyPr/><a:lstStyle/>'
            "<a:p><a:r><a:t>Expanded</a:t></a:r></a:p></dgm:t></dgm:pt>"
            "</dgm:ptLst><dgm:cxnLst/><dgm:bg/><dgm:whole/><dgm:extLst>"
            '<a:ext uri="http://schemas.microsoft.com/office/drawing/2008/diagram">'
            f'<dsp:dataModelExt xmlns:dsp="{_NS_DSP}" relId="rId4"/>'
            "</a:ext></dgm:extLst></dgm:dataModel>"
        )
        layout_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<dgm:layoutDef xmlns:dgm="{_NS_DGM}" uniqueId="{lo_uid}"/>'
        )
        drawing_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<dsp:drawing xmlns:dsp="{_NS_DSP}" xmlns:a="{_NS_A}">'
            "<dsp:spTree>"
            '<dsp:nvGrpSpPr><dsp:cNvPr id="0" name=""/><dsp:cNvGrpSpPr/></dsp:nvGrpSpPr>'
            "<dsp:grpSpPr/>"
            '<dsp:sp modelId="s1">'
            '<dsp:nvSpPr><dsp:cNvPr id="0" name=""/><dsp:cNvSpPr/></dsp:nvSpPr>'
            '<dsp:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="2032000" cy="2032000"/></a:xfrm>'
            '<a:prstGeom prst="pie"><a:avLst>'
            '<a:gd name="adj1" fmla="val 5400000"/><a:gd name="adj2" fmla="val 16200000"/>'
            "</a:avLst></a:prstGeom>"
            '<a:solidFill><a:schemeClr val="accent3"/></a:solidFill><a:ln><a:noFill/></a:ln>'
            "</dsp:spPr></dsp:sp>"
            '<dsp:sp modelId="s2">'
            '<dsp:nvSpPr><dsp:cNvPr id="0" name=""/><dsp:cNvSpPr/></dsp:nvSpPr>'
            "<dsp:spPr>"
            '<a:xfrm><a:off x="1016000" y="0"/><a:ext cx="4064000" cy="2032000"/></a:xfrm>'
            '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom>'
            '<a:solidFill><a:srgbClr val="FFFFFF"/></a:solidFill>'
            '<a:ln w="12700"><a:solidFill><a:schemeClr val="accent3"/></a:solidFill></a:ln>'
            "</dsp:spPr>"
            '<dsp:txBody><a:bodyPr lIns="0" tIns="0" rIns="0" bIns="0"/><a:lstStyle/>'
            '<a:p><a:r><a:rPr sz="2400"/><a:t>Expanded</a:t></a:r></a:p></dsp:txBody>'
            '<dsp:txXfrm><a:off x="1016000" y="0"/><a:ext cx="2032000" cy="2032000"/></dsp:txXfrm>'
            "</dsp:sp>"
            '<dsp:sp modelId="s3">'
            '<dsp:nvSpPr><dsp:cNvPr id="0" name=""/><dsp:cNvSpPr/></dsp:nvSpPr>'
            "<dsp:spPr>"
            '<a:xfrm><a:off x="3048000" y="0"/><a:ext cx="2032000" cy="2032000"/></a:xfrm>'
            '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom>'
            "<a:noFill/><a:ln><a:noFill/></a:ln>"
            '<a:effectLst><a:outerShdw blurRad="40000" dist="23000" dir="5400000">'
            '<a:srgbClr val="000000"><a:alpha val="40000"/></a:srgbClr>'
            "</a:outerShdw></a:effectLst>"
            "</dsp:spPr>"
            "<dsp:txBody><a:bodyPr/><a:lstStyle/>"
            "<a:p><a:r><a:t>Right</a:t></a:r></a:p></dsp:txBody>"
            "</dsp:sp></dsp:spTree></dsp:drawing>"
        )
        drw_rel_type = "http://schemas.microsoft.com/office/2007/relationships/diagramDrawing"
        slide_rels = (
            f'<Relationship Id="rId2" Type="{_REL_OD}/diagramData" '
            'Target="../diagrams/data1.xml"/>'
            f'<Relationship Id="rId3" Type="{_REL_OD}/diagramLayout" '
            'Target="../diagrams/layout1.xml"/>'
            f'<Relationship Id="rId4" Type="{drw_rel_type}" '
            'Target="../diagrams/drawing1.xml"/>'
        )
        pptx_path = _build_minimal_pptx(
            tmp_path / "smartart_drawing.pptx",
            slide_xml,
            slide_rels=slide_rels,
            extra_parts={
                "ppt/diagrams/data1.xml": data_xml,
                "ppt/diagrams/layout1.xml": layout_xml,
                "ppt/diagrams/drawing1.xml": drawing_xml,
            },
        )
        pres = read_pptx(str(pptx_path))
        diag = pres.slides[0].shapes[0]
        assert diag.sa is not None and diag.sa.get("from_drawing") is True
        assert [k.geom for k in diag.kids] == ["pie", "rect", "rect"]
        assert diag.kids[0].adj == {"adj1": 5400000.0, "adj2": 16200000.0}
        assert diag.kids[1].text is not None
        assert diag.kids[1].text.insets[2] > 150.0

        img = render_slide_high_fidelity(
            pres.slides[0], pres, width=int(pres.w), height=int(pres.h)
        )
        pie_pixel = img.pixelColor(75, 180)
        assert pie_pixel.green() > pie_pixel.blue() + 20
        right_bg_pixel = img.pixelColor(410, 120)
        assert right_bg_pixel == QColor("#FFFFFF")

    def test_smartart_text_turned_back_against_its_shape_is_level(
        self, tmp_path: Path, qapp
    ) -> None:
        """The trapezoids of tdf149840 on a slide: their labels read level (#1019)."""
        source = zipfile.ZipFile(
            Path(__file__).parents[1]
            / "docs/word/craft/libreoffice__29c21b956cb4__tdf149840_SmartArtBackground.docx"
        )
        parts = {
            f"ppt/diagrams/{name}1.xml": source.read(f"word/diagrams/{name}1.xml").decode()
            for name in ("data", "layout", "drawing")
        }
        rel_id = parts["ppt/diagrams/data1.xml"].split('relId="')[1].split('"')[0]
        slide_xml = (
            f'<p:sld xmlns:p="{_NS_P}" xmlns:a="{_NS_A}" xmlns:r="{_NS_R}"><p:cSld><p:spTree>'
            '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
            '<p:grpSpPr/><p:graphicFrame><p:nvGraphicFramePr><p:cNvPr id="13" name="D"/>'
            "<p:cNvGraphicFramePr/><p:nvPr/></p:nvGraphicFramePr>"
            '<p:xfrm><a:off x="635000" y="1270000"/><a:ext cx="3441700" cy="1812925"/></p:xfrm>'
            '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/diagram">'
            f'<dgm:relIds xmlns:dgm="{_NS_DGM}" r:dm="rId2" r:lo="rId3"/>'
            "</a:graphicData></a:graphic></p:graphicFrame></p:spTree></p:cSld></p:sld>"
        )
        drw_rel_type = "http://schemas.microsoft.com/office/2007/relationships/diagramDrawing"
        rels = "".join(
            f'<Relationship Id="{rid}" Type="{kind}" Target="../diagrams/{name}1.xml"/>'
            for rid, kind, name in (
                ("rId2", f"{_REL_OD}/diagramData", "data"),
                ("rId3", f"{_REL_OD}/diagramLayout", "layout"),
                (rel_id, drw_rel_type, "drawing"),
            )
        )
        path = _build_minimal_pptx(
            tmp_path / "trapezoids.pptx", slide_xml, slide_rels=rels, extra_parts=parts
        )
        pres = read_pptx(str(path))
        kids = pres.slides[0].shapes[0].kids
        assert [(k.rot, k.text.vert) for k in kids] == [(270.0, "vert")] * 2
        img = render_slide_high_fidelity(
            pres.slides[0], pres, width=int(pres.w), height=int(pres.h)
        )
        for kid in kids:
            # On the slide the shape stands on its side about its centre.
            cx, cy = kid.x + kid.w / 2, kid.y + kid.h / 2
            ink = [
                (x, y)
                for x in range(int(cx - kid.h / 2), int(cx + kid.h / 2))
                for y in range(int(cy - kid.w / 2), int(cy + kid.w / 2))
                if (c := img.pixelColor(x, y)).blue() > c.green() + 60 and c.blue() > c.red()
            ]
            xs, ys = [x for x, _y in ink], [y for _x, y in ink]
            assert max(xs) - min(xs) > max(ys) - min(ys)  # wider than high: level
            assert min(xs) - (cx - kid.h / 2) < 12  # at the left inset of the text

    def test_chevron1_layout_without_drawing_xml_renders_chevrons(
        self, tmp_path: Path, qapp
    ) -> None:
        slide_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<p:sld xmlns:p="{_NS_P}" xmlns:a="{_NS_A}" xmlns:r="{_NS_R}">'
            "<p:cSld><p:spTree>"
            '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
            "<p:grpSpPr/><p:graphicFrame>"
            '<p:nvGraphicFramePr><p:cNvPr id="4" name="Diagram 3"/>'
            "<p:cNvGraphicFramePr/><p:nvPr/></p:nvGraphicFramePr>"
            '<p:xfrm><a:off x="1524000" y="1397000"/><a:ext cx="6096000" cy="2317752"/></p:xfrm>'
            '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/diagram">'
            f'<dgm:relIds xmlns:dgm="{_NS_DGM}" r:dm="rId2" r:lo="rId3"/>'
            "</a:graphicData></a:graphic></p:graphicFrame></p:spTree></p:cSld></p:sld>"
        )
        lo_uid = "urn:microsoft.com/office/officeart/2005/8/layout/chevron1"
        cs_uid = "urn:microsoft.com/office/officeart/2005/8/colors/accent1_2"
        data_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<dgm:dataModel xmlns:dgm="{_NS_DGM}" xmlns:a="{_NS_A}">'
            "<dgm:ptLst>"
            f'<dgm:pt modelId="doc" type="doc"><dgm:prSet loTypeId="{lo_uid}" '
            f'csTypeId="{cs_uid}"/></dgm:pt>'
            '<dgm:pt modelId="1"><dgm:t><a:bodyPr/><a:lstStyle/>'
            "<a:p><a:r><a:t>first</a:t></a:r></a:p></dgm:t></dgm:pt>"
            '<dgm:pt modelId="2"><dgm:t><a:bodyPr/><a:lstStyle/>'
            "<a:p><a:r><a:t>second</a:t></a:r></a:p></dgm:t></dgm:pt>"
            "</dgm:ptLst><dgm:cxnLst/><dgm:bg/><dgm:whole/></dgm:dataModel>"
        )
        layout_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<dgm:layoutDef xmlns:dgm="{_NS_DGM}" uniqueId="{lo_uid}"/>'
        )
        slide_rels = (
            f'<Relationship Id="rId2" Type="{_REL_OD}/diagramData" '
            'Target="../diagrams/data1.xml"/>'
            f'<Relationship Id="rId3" Type="{_REL_OD}/diagramLayout" '
            'Target="../diagrams/layout1.xml"/>'
        )
        pptx_path = _build_minimal_pptx(
            tmp_path / "chevron1.pptx",
            slide_xml,
            slide_rels=slide_rels,
            extra_parts={
                "ppt/diagrams/data1.xml": data_xml,
                "ppt/diagrams/layout1.xml": layout_xml,
            },
        )
        pres = read_pptx(str(pptx_path))
        diag = pres.slides[0].shapes[0]
        assert diag.sa is not None and diag.sa.get("layout") == "chevron"
        assert len(diag.kids) == 2
        assert all(k.geom == "chevron" for k in diag.kids)


class TestScene3DExtrusion:
    """a:scene3d and a:sp3d parsing, boundingRect expansion, and extruded 3D wall rendering."""

    def test_scene3d_helpers_and_extrusion_render(self, tmp_path: Path, qapp) -> None:
        s3d = {
            "camera": "legacyObliqueBottomRight",
            "lat": 0.0,
            "lon": 10.0,
            "rev": 20.0,
            "light_dir": "t",
            "extrusion_h": 36.0,
            "extrusion_color": "#89C064",
        }
        ex, ey = extrusion_vector(s3d)
        assert ex > 10.0 and ey > 10.0
        assert not scene3d_transform(100.0, 100.0, s3d).isIdentity()

        slide_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<p:sld xmlns:p="{_NS_P}" xmlns:a="{_NS_A}">'
            "<p:cSld><p:spTree>"
            '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
            "<p:grpSpPr/><p:sp>"
            '<p:nvSpPr><p:cNvPr id="2" name="Star"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>'
            "<p:spPr>"
            '<a:xfrm><a:off x="1524000" y="1524000"/><a:ext cx="2160000" cy="2160000"/></a:xfrm>'
            '<a:prstGeom prst="plaque"><a:avLst><a:gd name="adj" fmla="val 50000"/>'
            "</a:avLst></a:prstGeom>"
            '<a:solidFill><a:srgbClr val="F4B183"/></a:solidFill><a:ln><a:noFill/></a:ln>'
            '<a:scene3d><a:camera prst="legacyObliqueBottomRight">'
            '<a:rot lat="0" lon="600000" rev="1200000"/></a:camera>'
            '<a:lightRig rig="threePt" dir="t"/></a:scene3d>'
            '<a:sp3d z="228600" extrusionH="457200">'
            '<a:extrusionClr><a:srgbClr val="89C064"/></a:extrusionClr></a:sp3d>'
            "</p:spPr></p:sp></p:spTree></p:cSld></p:sld>"
        )
        pptx_path = _build_minimal_pptx(tmp_path / "scene3d.pptx", slide_xml)
        pres = read_pptx(str(pptx_path))
        sh = pres.slides[0].shapes[0]
        parsed_s3d = getattr(sh, "scene3d", None)
        assert parsed_s3d is not None
        assert parsed_s3d["camera"] == "legacyObliqueBottomRight"
        assert parsed_s3d["extrusion_color"] == "#89C064"
        assert parsed_s3d["extrusion_h"] == pytest.approx(36.0, abs=0.2)

        item = ShapeGraphicsItem(sh)
        br = item.boundingRect()
        assert br.width() > sh.w + 20.0
        assert br.height() > sh.h + 20.0

        img = render_slide_high_fidelity(
            pres.slides[0], pres, width=int(pres.w), height=int(pres.h)
        )
        has_green_wall = any(
            img.pixelColor(x, y).green() > img.pixelColor(x, y).red() + 15
            and img.pixelColor(x, y).green() > img.pixelColor(x, y).blue() + 15
            for x in range(140, 320, 4)
            for y in range(140, 320, 4)
        )
        assert has_green_wall


class TestChartThemingAndColors:
    """Dark-theme chart background gradient, series colors, markers, and contrast."""

    def test_dark_gradient_bg_and_series_colors_not_masked_by_shadow(self, qapp) -> None:
        xml = (
            f'<c:chartSpace xmlns:c="{_NS_C}" xmlns:a="{_NS_A}">'
            "<c:chart><c:title><c:tx><c:rich><a:bodyPr/><a:lstStyle/><a:p>"
            '<a:pPr><a:defRPr sz="1260" b="1"><a:solidFill>'
            '<a:schemeClr val="lt1"><a:lumMod val="95000"/></a:schemeClr>'
            "</a:solidFill></a:defRPr></a:pPr>"
            '<a:r><a:rPr lang="en-US"/><a:t>Total Sales Overtime</a:t></a:r>'
            "</a:p></c:rich></c:tx></c:title>"
            '<c:plotArea><c:lineChart><c:grouping val="standard"/>'
            '<c:ser><c:idx val="0"/><c:order val="0"/><c:tx><c:v>Arabica</c:v></c:tx>'
            '<c:spPr><a:ln w="34925"><a:solidFill><a:schemeClr val="accent1"/>'
            "</a:solidFill></a:ln>"
            '<a:effectLst><a:outerShdw><a:srgbClr val="000000"/></a:outerShdw></a:effectLst>'
            "</c:spPr>"
            '<c:marker><c:symbol val="circle"/><c:size val="6"/></c:marker>'
            '<c:cat><c:strLit><c:ptCount val="2"/>'
            '<c:pt idx="0"><c:v>Jan</c:v></c:pt><c:pt idx="1"><c:v>Feb</c:v></c:pt>'
            "</c:strLit></c:cat>"
            '<c:val><c:numLit><c:ptCount val="2"/>'
            '<c:pt idx="0"><c:v>10</c:v></c:pt><c:pt idx="1"><c:v>30</c:v></c:pt>'
            "</c:numLit></c:val></c:ser>"
            '<c:ser><c:idx val="1"/><c:order val="1"/><c:tx><c:v>Excelsa</c:v></c:tx>'
            '<c:spPr><a:ln w="34925"><a:solidFill><a:schemeClr val="accent2"/>'
            "</a:solidFill></a:ln>"
            '<a:effectLst><a:outerShdw><a:srgbClr val="000000"/></a:outerShdw></a:effectLst>'
            "</c:spPr>"
            '<c:marker><c:symbol val="circle"/><c:size val="6"/></c:marker>'
            '<c:cat><c:strLit><c:ptCount val="2"/>'
            '<c:pt idx="0"><c:v>Jan</c:v></c:pt><c:pt idx="1"><c:v>Feb</c:v></c:pt>'
            "</c:strLit></c:cat>"
            '<c:val><c:numLit><c:ptCount val="2"/>'
            '<c:pt idx="0"><c:v>25</c:v></c:pt><c:pt idx="1"><c:v>15</c:v></c:pt>'
            "</c:numLit></c:val></c:ser>"
            '<c:axId val="1"/><c:axId val="2"/></c:lineChart>'
            '<c:catAx><c:axId val="1"/><c:scaling/><c:delete val="0"/>'
            '<c:axPos val="b"/><c:crossAx val="2"/></c:catAx>'
            '<c:valAx><c:axId val="2"/><c:scaling/><c:delete val="0"/>'
            '<c:axPos val="l"/><c:majorGridlines/><c:crossAx val="1"/></c:valAx>'
            "<c:spPr><a:noFill/></c:spPr></c:plotArea>"
            '<c:legend><c:legendPos val="r"/></c:legend></c:chart>'
            "<c:spPr><a:gradFill><a:gsLst>"
            '<a:gs pos="0"><a:schemeClr val="dk1">'
            '<a:lumMod val="65000"/><a:lumOff val="35000"/></a:schemeClr></a:gs>'
            '<a:gs pos="100000"><a:schemeClr val="dk1">'
            '<a:lumMod val="85000"/><a:lumOff val="15000"/></a:schemeClr></a:gs>'
            '</a:gsLst><a:path path="circle">'
            '<a:fillToRect l="50000" t="50000" r="50000" b="50000"/></a:path>'
            "</a:gradFill></c:spPr></c:chartSpace>"
        )
        accents = ["#4472C4", "#ED7D31", "#A5A5A5", "#FFC000", "#5B9BD5", "#70AD47"]
        chart = parse_chart_xml(xml, worksheet_defaults=True, theme_accents=accents)
        assert chart.bg is not None and chart.bg.get("t") == "grad"
        assert chart.title_tx.get("color") == "#F2F2F2"
        assert chart.series[0].color == "#4472C4"
        assert chart.series[1].color == "#ED7D31"
        assert chart.series[0].marker == {"sym": "circle", "size": 6.0}

        chart2 = ChartData.from_dict(chart.to_dict())
        assert chart2.bg == chart.bg

        img = QImage(400, 260, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.white)
        p = QPainter(img)
        ChartPainter.paint_chart(p, chart2, QRectF(0, 0, 400, 260))
        p.end()

        corner = img.pixelColor(4, 4)
        assert corner.red() < 80 and corner.green() < 80 and corner.blue() < 80
        has_blue = any(
            img.pixelColor(x, y).blue() > 160 and img.pixelColor(x, y).red() < 110
            for x in range(30, 390, 4)
            for y in range(30, 230, 4)
        )
        has_orange = any(
            img.pixelColor(x, y).red() > 200 and img.pixelColor(x, y).blue() < 90
            for x in range(30, 390, 4)
            for y in range(30, 230, 4)
        )
        assert has_blue and has_orange

    def test_blur_qimage_produces_soft_halo(self, qapp) -> None:
        img = QImage(80, 80, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)
        p = QPainter(img)
        p.fillRect(25, 25, 30, 30, QColor(0, 0, 0, 200))
        p.end()
        out = blur_qimage(img, 5.0)
        assert out.pixelColor(20, 40).alpha() > 0


class TestCorpusDocumentsIfPresent:
    """Optional corpus checks when full_corpus fixtures are available locally."""

    _ROOT = Path(__file__).resolve().parents[2] / "tests" / "docs" / "full_corpus"
    _BNC = _ROOT / "powerpoint" / "libreoffice__512c52a7bba1__bnc862510_5.pptx"
    _MAXDEPTH = _ROOT / "powerpoint" / "libreoffice__1b8aa7727753__smartart-maxdepth.pptx"
    _SCENE3D = (
        _ROOT / "powerpoint" / "libreoffice__f56ab5384ade__Scene3d_legacyObliqueBottomRight.pptx"
    )
    _COFFEE = _ROOT / "excel" / "supplemental__coffeeSalesProject.xlsx"

    @pytest.mark.skipif(not _BNC.exists(), reason="full_corpus PPTX fixtures not present")
    def test_corpus_bnc862510_5_and_smartart_maxdepth(self, qapp) -> None:
        pres1 = read_pptx(str(self._BNC))
        diag1 = pres1.slides[0].shapes[0]
        assert len(diag1.kids) == 3
        assert diag1.kids[0].geom == "pie"

        pres2 = read_pptx(str(self._MAXDEPTH))
        diag2 = pres2.slides[0].shapes[0]
        assert len(diag2.kids) == 2
        assert all(k.geom == "chevron" for k in diag2.kids)

    @pytest.mark.skipif(not _SCENE3D.exists(), reason="full_corpus Scene3d fixture not present")
    def test_corpus_scene3d_legacy_oblique(self, qapp) -> None:
        pres = read_pptx(str(self._SCENE3D))
        star = [s for s in pres.slides[0].shapes if s.geom == "plaque"][0]
        s3d = getattr(star, "scene3d", None)
        assert s3d is not None
        assert s3d["camera"] == "legacyObliqueBottomRight"

    @pytest.mark.skipif(not _COFFEE.exists(), reason="full_corpus coffeeSalesProject not present")
    def test_corpus_coffee_sales_chart(self, qapp) -> None:
        accents = ["#4472C4", "#ED7D31", "#A5A5A5", "#FFC000", "#5B9BD5", "#70AD47"]
        with zipfile.ZipFile(self._COFFEE) as z:
            chart = parse_chart_xml(
                z.read("xl/charts/chart1.xml"), worksheet_defaults=True, theme_accents=accents
            )
        assert chart.bg is not None and chart.bg.get("t") == "grad"
        assert [s.color for s in chart.series] == ["#4472C4", "#ED7D31", "#A5A5A5", "#FFC000"]
