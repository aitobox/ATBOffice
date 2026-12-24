# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Regression tests for visual parity fixes discovered on big_files corpus."""

from __future__ import annotations

import io
import struct
import zipfile
from xml.etree import ElementTree as ET

import pytest
from PySide6.QtCore import QBuffer, QIODevice, QRectF
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QGraphicsScene

from atboffice.modules.presentation.io import read_pptx
from atboffice.modules.presentation.io.writer_text import body_properties_to_xml
from atboffice.modules.presentation.views.background_renderer import paint_fill_rect
from atboffice.modules.presentation.views.geometry_helper import create_shape_path
from atboffice.modules.presentation.views.shape_item import ShapeGraphicsItem
from atboffice.modules.presentation.views.text_editor import ShapeTextEditorItem
from atboffice.modules.spreadsheet.io.xlsx_drawing_shapes import (
    DrawingContext,
    parse_shape_element,
)
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.excel_units import excel_mdw
from atboffice.modules.spreadsheet.models.sheet_model import SheetDataModel
from atboffice.modules.spreadsheet.views.grid_viewport import GridViewport
from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.layout.portions import layout_paragraph
from atboffice.modules.writer.layout.wrap import FloatBox
from atboffice.modules.writer.models.document import (
    Document,
    TextItem,
    reindex,
)
from atboffice.modules.writer.models.document import (
    Paragraph as WriterParagraph,
)
from atboffice.modules.writer.models.drawing import (
    PictureItem,
    WrapDist,
    WrapMode,
    WrapSide,
)
from atboffice.modules.writer.models.properties import (
    IndentProperties,
    ParagraphProperties,
    RunProperties,
    SectionProperties,
)
from atboffice.modules.writer.views.canvas_view import ViewMode, WriterCanvasView
from atboffice.vfs import etree as vfs_et

_NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
_NS_P = "http://schemas.openxmlformats.org/presentationml/2006/main"
_NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
_CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
_REL_DOC = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"
_REL_SLIDE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide"
_REL_LAYOUT = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout"
_REL_MASTER = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster"
_REL_THEME = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme"
_REL_IMAGE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image"
_REL_SHEET = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet"
_REL_STYLES = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles"


def _png_bytes(color: tuple[int, int, int, int] = (20, 120, 220, 255)) -> bytes:
    """Create a small solid PNG byte payload via Qt."""
    img = QImage(16, 16, QImage.Format.Format_ARGB32)
    img.fill(QColor(*color))
    qbuf = QBuffer()
    qbuf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(qbuf, "PNG")
    return bytes(qbuf.data())


def _emf_bytes() -> bytes:
    """Build a minimal 88-byte valid EMF header + EOF record."""
    header = bytearray(88)
    struct.pack_into("<II", header, 0, 1, 88)
    struct.pack_into("<iiii", header, 8, 0, 0, 99, 99)
    struct.pack_into("<iiii", header, 24, 0, 0, 2000, 1500)
    struct.pack_into("<II", header, 40, 0x464D4520, 0x00010000)
    struct.pack_into("<IIHH", header, 48, 108, 2, 0, 0)
    struct.pack_into("<iiii", header, 64, 100, 100, 50, 50)
    eof = struct.pack("<IIIII", 14, 20, 0, 16, 20)
    return bytes(header) + eof


def _build_pptx(
    slide_xml: str,
    slide_rels: str = "",
    master_xml: str = "",
    master_rels: str = "",
    extra_parts: dict[str, bytes] | None = None,
) -> bytes:
    """Create a minimal PPTX zip archive."""
    buf = io.BytesIO()
    ct_pres = "application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"
    ct_slide = "application/vnd.openxmlformats-officedocument.presentationml.slide+xml"
    ct_layout = "application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"
    ct_master = "application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml"
    ct_theme = "application/vnd.openxmlformats-officedocument.theme+xml"
    types_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Types xmlns="{_CT_NS}">'
        '<Default Extension="rels" '
        'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Default Extension="png" ContentType="image/png"/>'
        f'<Override PartName="/ppt/presentation.xml" ContentType="{ct_pres}"/>'
        f'<Override PartName="/ppt/slides/slide1.xml" ContentType="{ct_slide}"/>'
        f'<Override PartName="/ppt/slideLayouts/slideLayout1.xml" ContentType="{ct_layout}"/>'
        f'<Override PartName="/ppt/slideMasters/slideMaster1.xml" ContentType="{ct_master}"/>'
        f'<Override PartName="/ppt/theme/theme1.xml" ContentType="{ct_theme}"/>'
        "</Types>"
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Relationships xmlns="{_REL_NS}">'
        f'<Relationship Id="rId1" Type="{_REL_DOC}" Target="ppt/presentation.xml"/>'
        "</Relationships>"
    )
    pres_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<p:presentation xmlns:p="{_NS_P}" xmlns:r="{_NS_R}">'
        '<p:sldSz cx="9144000" cy="5143500"/>'
        '<p:sldIdLst><p:sldId id="256" r:id="rId2"/></p:sldIdLst>'
        "</p:presentation>"
    )
    pres_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Relationships xmlns="{_REL_NS}">'
        f'<Relationship Id="rId1" Type="{_REL_THEME}" Target="theme/theme1.xml"/>'
        f'<Relationship Id="rId2" Type="{_REL_SLIDE}" Target="slides/slide1.xml"/>'
        f'<Relationship Id="rId3" Type="{_REL_MASTER}" Target="slideMasters/slideMaster1.xml"/>'
        "</Relationships>"
    )
    empty_sp_tree = (
        "<p:spTree><p:nvGrpSpPr>"
        '<p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/>'
        "</p:nvGrpSpPr><p:grpSpPr/></p:spTree>"
    )
    layout_xml = (
        f'<p:sldLayout xmlns:p="{_NS_P}" xmlns:a="{_NS_A}" xmlns:r="{_NS_R}">'
        f"<p:cSld>{empty_sp_tree}</p:cSld></p:sldLayout>"
    )
    layout_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Relationships xmlns="{_REL_NS}">'
        f'<Relationship Id="rId1" Type="{_REL_MASTER}" Target="../slideMasters/slideMaster1.xml"/>'
        "</Relationships>"
    )
    default_master = (
        f'<p:sldMaster xmlns:p="{_NS_P}" xmlns:a="{_NS_A}" xmlns:r="{_NS_R}">'
        f"<p:cSld>{empty_sp_tree}</p:cSld></p:sldMaster>"
    )
    default_slide_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Relationships xmlns="{_REL_NS}">'
        f'<Relationship Id="rId1" Type="{_REL_LAYOUT}" Target="../slideLayouts/slideLayout1.xml"/>'
        "</Relationships>"
    )
    theme_xml = (
        f'<a:theme xmlns:a="{_NS_A}" name="T">'
        '<a:themeElements><a:clrScheme name="C">'
        '<a:dk1><a:srgbClr val="000000"/></a:dk1><a:lt1><a:srgbClr val="FFFFFF"/></a:lt1>'
        '<a:dk2><a:srgbClr val="111111"/></a:dk2><a:lt2><a:srgbClr val="EEEEEE"/></a:lt2>'
        '<a:accent1><a:srgbClr val="4472C4"/></a:accent1>'
        '<a:accent2><a:srgbClr val="ED7D31"/></a:accent2>'
        '<a:accent3><a:srgbClr val="A5A5A5"/></a:accent3>'
        '<a:accent4><a:srgbClr val="FFC000"/></a:accent4>'
        '<a:accent5><a:srgbClr val="5B9BD5"/></a:accent5>'
        '<a:accent6><a:srgbClr val="70AD47"/></a:accent6>'
        '<a:hlink><a:srgbClr val="0563C1"/></a:hlink>'
        '<a:folHlink><a:srgbClr val="954F72"/></a:folHlink>'
        "</a:clrScheme></a:themeElements></a:theme>"
    )
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", types_xml)
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("ppt/presentation.xml", pres_xml)
        zf.writestr("ppt/_rels/presentation.xml.rels", pres_rels)
        zf.writestr("ppt/theme/theme1.xml", theme_xml)
        zf.writestr("ppt/slideLayouts/slideLayout1.xml", layout_xml)
        zf.writestr("ppt/slideLayouts/_rels/slideLayout1.xml.rels", layout_rels)
        zf.writestr("ppt/slideMasters/slideMaster1.xml", master_xml or default_master)
        if master_rels:
            zf.writestr("ppt/slideMasters/_rels/slideMaster1.xml.rels", master_rels)
        zf.writestr("ppt/slides/slide1.xml", slide_xml)
        zf.writestr("ppt/slides/_rels/slide1.xml.rels", slide_rels or default_slide_rels)
        for path, payload in (extra_parts or {}).items():
            zf.writestr(path, payload)
    return buf.getvalue()


def _build_xlsx(sheet_xml: str, styles_xml: str | None = None) -> bytes:
    """Create a minimal XLSX zip archive with one worksheet."""
    buf = io.BytesIO()
    ct_wb = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"
    ct_ws = "application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"
    ct_st = "application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"
    types_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Types xmlns="{_CT_NS}">'
        '<Default Extension="rels" '
        'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        f'<Override PartName="/xl/workbook.xml" ContentType="{ct_wb}"/>'
        f'<Override PartName="/xl/worksheets/sheet1.xml" ContentType="{ct_ws}"/>'
        f'<Override PartName="/xl/styles.xml" ContentType="{ct_st}"/>'
        "</Types>"
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Relationships xmlns="{_REL_NS}">'
        f'<Relationship Id="rId1" Type="{_REL_DOC}" Target="xl/workbook.xml"/>'
        "</Relationships>"
    )
    wb_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        f'xmlns:r="{_NS_R}">'
        '<sheets><sheet name="Sheet1" sheetId="1" r:id="rId1"/></sheets>'
        "</workbook>"
    )
    wb_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Relationships xmlns="{_REL_NS}">'
        f'<Relationship Id="rId1" Type="{_REL_SHEET}" Target="worksheets/sheet1.xml"/>'
        f'<Relationship Id="rId2" Type="{_REL_STYLES}" Target="styles.xml"/>'
        "</Relationships>"
    )
    default_styles = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<fonts count="2">'
        '<font><sz val="11"/><name val="等线"/></font>'
        '<font><sz val="28"/><name val="等线"/></font>'
        "</fonts>"
        '<fills count="2">'
        '<fill><patternFill patternType="none"/></fill>'
        '<fill><patternFill patternType="gray125"/></fill>'
        "</fills>"
        '<borders count="1"><border/></borders>'
        '<cellStyleXfs count="1">'
        '<xf numFmtId="0" fontId="0" fillId="0" borderId="0"/>'
        "</cellStyleXfs>"
        '<cellXfs count="2">'
        '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
        '<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0"/>'
        "</cellXfs>"
        "</styleSheet>"
    )
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", types_xml)
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("xl/workbook.xml", wb_xml)
        zf.writestr("xl/_rels/workbook.xml.rels", wb_rels)
        zf.writestr("xl/styles.xml", styles_xml or default_styles)
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Presentation (Lectern) tests
# ---------------------------------------------------------------------------


def test_pptx_show_master_sp_on_slide_root() -> None:
    """<p:sld showMasterSp='0'> hides master shapes while keeping default False."""
    sp_tree = (
        "<p:spTree><p:nvGrpSpPr>"
        '<p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/>'
        "</p:nvGrpSpPr><p:grpSpPr/></p:spTree>"
    )
    hidden_xml = (
        f'<p:sld xmlns:p="{_NS_P}" xmlns:a="{_NS_A}" showMasterSp="0">'
        f"<p:cSld>{sp_tree}</p:cSld></p:sld>"
    )
    shown_xml = f'<p:sld xmlns:p="{_NS_P}" xmlns:a="{_NS_A}"><p:cSld>{sp_tree}</p:cSld></p:sld>'
    pres_hidden = read_pptx(_build_pptx(hidden_xml))
    pres_shown = read_pptx(_build_pptx(shown_xml))
    assert pres_hidden.slides[0].hide_master is True
    assert pres_shown.slides[0].hide_master is False


def test_pptx_slide_and_master_bg_blip_fill(qapp) -> None:
    """<p:bg>/<p:bgPr>/<a:blipFill> populates image_bytes on slide and master and paints it."""
    png_data = _png_bytes((15, 160, 90, 255))
    sp_tree = (
        "<p:spTree><p:nvGrpSpPr>"
        '<p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/>'
        "</p:nvGrpSpPr><p:grpSpPr/></p:spTree>"
    )
    slide_xml = (
        f'<p:sld xmlns:p="{_NS_P}" xmlns:a="{_NS_A}" xmlns:r="{_NS_R}">'
        '<p:cSld><p:bg><p:bgPr><a:blipFill><a:blip r:embed="rId2"/></a:blipFill>'
        f"</p:bgPr></p:bg>{sp_tree}</p:cSld></p:sld>"
    )
    slide_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Relationships xmlns="{_REL_NS}">'
        f'<Relationship Id="rId1" Type="{_REL_LAYOUT}" Target="../slideLayouts/slideLayout1.xml"/>'
        f'<Relationship Id="rId2" Type="{_REL_IMAGE}" Target="../media/bg.png"/>'
        "</Relationships>"
    )
    master_xml = (
        f'<p:sldMaster xmlns:p="{_NS_P}" xmlns:a="{_NS_A}" xmlns:r="{_NS_R}">'
        '<p:cSld><p:bg><p:bgPr><a:blipFill><a:blip r:embed="rId9"/></a:blipFill>'
        f"</p:bgPr></p:bg>{sp_tree}</p:cSld></p:sldMaster>"
    )
    master_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Relationships xmlns="{_REL_NS}">'
        f'<Relationship Id="rId9" Type="{_REL_IMAGE}" Target="../media/bg.png"/>'
        "</Relationships>"
    )
    pres = read_pptx(
        _build_pptx(
            slide_xml,
            slide_rels=slide_rels,
            master_xml=master_xml,
            master_rels=master_rels,
            extra_parts={"ppt/media/bg.png": png_data},
        )
    )
    bg = pres.slides[0].bg
    assert bg is not None
    assert bg.type == "img"
    assert bg.image_bytes == png_data

    canvas = QImage(32, 32, QImage.Format.Format_ARGB32)
    canvas.fill(QColor(255, 255, 255, 255))
    painter = QPainter(canvas)
    paint_fill_rect(painter, QRectF(0, 0, 32, 32), bg)
    painter.end()
    px = canvas.pixelColor(16, 16)
    assert (px.red(), px.green(), px.blue()) == (15, 160, 90)

    # Slide without own <p:bg> inherits master <p:bg>/<a:blipFill>
    plain_slide = (
        f'<p:sld xmlns:p="{_NS_P}" xmlns:a="{_NS_A}" xmlns:r="{_NS_R}">'
        f"<p:cSld>{sp_tree}</p:cSld></p:sld>"
    )
    pres_inh = read_pptx(
        _build_pptx(
            plain_slide,
            master_xml=master_xml,
            master_rels=master_rels,
            extra_parts={"ppt/media/bg.png": png_data},
        )
    )
    inh_bg = pres_inh.slides[0].bg
    assert inh_bg is not None
    assert inh_bg.type == "img"
    assert inh_bg.image_bytes == png_data


def test_pptx_sp_blip_fill_textless_and_text_shape() -> None:
    """Textless rect <p:sp> with <a:blipFill> becomes image; text shape keeps Fill.image_fill."""
    png_data = _png_bytes((200, 40, 40, 255))
    xfrm = '<a:xfrm><a:off x="0" y="0"/><a:ext cx="1270000" cy="1270000"/></a:xfrm>'
    geom = '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom>'
    blip = '<a:blipFill><a:blip r:embed="rId2"/></a:blipFill>'
    slide_xml = (
        f'<p:sld xmlns:p="{_NS_P}" xmlns:a="{_NS_A}" xmlns:r="{_NS_R}">'
        "<p:cSld><p:spTree><p:nvGrpSpPr>"
        '<p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>'
        "<p:sp><p:nvSpPr>"
        '<p:cNvPr id="2" name="picRect"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>'
        f"<p:spPr>{xfrm}{geom}{blip}</p:spPr></p:sp>"
        "<p:sp><p:nvSpPr>"
        '<p:cNvPr id="3" name="textBox"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>'
        f"<p:spPr>{xfrm}{geom}{blip}</p:spPr>"
        "<p:txBody><a:bodyPr/><a:lstStyle/><a:p><a:r><a:t>Hi</a:t></a:r></a:p></p:txBody>"
        "</p:sp></p:spTree></p:cSld></p:sld>"
    )
    slide_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Relationships xmlns="{_REL_NS}">'
        f'<Relationship Id="rId1" Type="{_REL_LAYOUT}" Target="../slideLayouts/slideLayout1.xml"/>'
        f'<Relationship Id="rId2" Type="{_REL_IMAGE}" Target="../media/sp.png"/>'
        "</Relationships>"
    )
    pres = read_pptx(
        _build_pptx(slide_xml, slide_rels=slide_rels, extra_parts={"ppt/media/sp.png": png_data})
    )
    shapes = pres.slides[0].shapes
    assert shapes[0].type == "image"
    assert shapes[0].media_item is not None
    assert shapes[0].media_item.poster_bytes == png_data
    assert shapes[1].type == "shape"
    assert shapes[1].fill.type == "img"
    assert shapes[1].fill.image_bytes == png_data


def test_pptx_nested_group_with_image_paints(qapp) -> None:
    """Nested <p:grpSp> containing a <p:pic> parses and paints its child picture pixels."""
    png_data = _png_bytes((220, 60, 20, 255))
    g_xfrm = (
        '<a:xfrm><a:off x="0" y="0"/><a:ext cx="1270000" cy="1270000"/>'
        '<a:chOff x="0" y="0"/><a:chExt cx="1270000" cy="1270000"/></a:xfrm>'
    )
    p_xfrm = '<a:xfrm><a:off x="0" y="0"/><a:ext cx="1270000" cy="1270000"/></a:xfrm>'
    slide_xml = (
        f'<p:sld xmlns:p="{_NS_P}" xmlns:a="{_NS_A}" xmlns:r="{_NS_R}">'
        "<p:cSld><p:spTree><p:nvGrpSpPr>"
        '<p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>'
        "<p:grpSp><p:nvGrpSpPr>"
        '<p:cNvPr id="10" name="outer"/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
        f"<p:grpSpPr>{g_xfrm}</p:grpSpPr>"
        "<p:grpSp><p:nvGrpSpPr>"
        '<p:cNvPr id="11" name="inner"/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
        f"<p:grpSpPr>{g_xfrm}</p:grpSpPr>"
        "<p:pic><p:nvPicPr>"
        '<p:cNvPr id="12" name="pic"/><p:cNvPicPr/><p:nvPr/></p:nvPicPr>'
        '<p:blipFill><a:blip r:embed="rId2"/></p:blipFill>'
        f'<p:spPr>{p_xfrm}<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>'
        "</p:pic></p:grpSp></p:grpSp></p:spTree></p:cSld></p:sld>"
    )
    slide_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Relationships xmlns="{_REL_NS}">'
        f'<Relationship Id="rId1" Type="{_REL_LAYOUT}" Target="../slideLayouts/slideLayout1.xml"/>'
        f'<Relationship Id="rId2" Type="{_REL_IMAGE}" Target="../media/kid.png"/>'
        "</Relationships>"
    )
    pres = read_pptx(
        _build_pptx(slide_xml, slide_rels=slide_rels, extra_parts={"ppt/media/kid.png": png_data})
    )
    grp = pres.slides[0].shapes[0]
    assert grp.type == "group"
    assert grp.kids[0].type == "group"
    assert grp.kids[0].kids[0].type == "image"

    scene = QGraphicsScene()
    scene.presentation = pres  # type: ignore[attr-defined]
    scene.slide = pres.slides[0]  # type: ignore[attr-defined]
    item = ShapeGraphicsItem(grp)
    scene.addItem(item)

    out = QImage(100, 100, QImage.Format.Format_ARGB32)
    out.fill(QColor(255, 255, 255, 255))
    painter = QPainter(out)
    item.paint(painter, None, None)
    painter.end()
    c = out.pixelColor(40, 40)
    assert (c.red(), c.green(), c.blue()) == (220, 60, 20)


@pytest.mark.parametrize("vert_mode", ["eaVert", "vert", "vert270"])
def test_pptx_text_body_vert_parse_roundtrip_and_render(qapp, vert_mode: str) -> None:
    """bodyPr/@vert parses, serializes back to XML, and renders non-empty text pixels."""
    xfrm = '<a:xfrm><a:off x="0" y="0"/><a:ext cx="1270000" cy="2540000"/></a:xfrm>'
    rpr = (
        '<a:rPr lang="zh-CN" sz="1800"><a:solidFill><a:srgbClr val="112233"/></a:solidFill></a:rPr>'
    )
    slide_xml = (
        f'<p:sld xmlns:p="{_NS_P}" xmlns:a="{_NS_A}">'
        "<p:cSld><p:spTree><p:nvGrpSpPr>"
        '<p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>'
        "<p:sp><p:nvSpPr>"
        '<p:cNvPr id="2" name="v"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>'
        f'<p:spPr>{xfrm}<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>'
        f'<p:txBody><a:bodyPr vert="{vert_mode}"/><a:lstStyle/>'
        f"<a:p><a:r>{rpr}<a:t>中秋节</a:t></a:r></a:p>"
        "</p:txBody></p:sp></p:spTree></p:cSld></p:sld>"
    )
    pres = read_pptx(_build_pptx(slide_xml))
    tb = pres.slides[0].shapes[0].text
    assert tb is not None
    assert tb.vert == vert_mode

    bpr_xml = body_properties_to_xml(tb)
    assert f'vert="{vert_mode}"' in bpr_xml

    img = QImage(120, 200, QImage.Format.Format_ARGB32)
    img.fill(QColor(255, 255, 255, 255))
    painter = QPainter(img)
    ShapeTextEditorItem.render_static_text(painter, tb, QRectF(0, 0, 120, 200))
    painter.end()

    non_white = sum(
        1
        for y in range(200)
        for x in range(120)
        if img.pixelColor(x, y).rgb() != QColor(255, 255, 255).rgb()
    )
    assert non_white > 10


# ---------------------------------------------------------------------------
# Writer (Quire) tests
# ---------------------------------------------------------------------------


def test_docx_object_vml_preview_parse_and_roundtrip() -> None:
    """<w:object>/<v:shape>/<v:imagedata> EMF preview parses and round-trips cleanly."""
    emf = _emf_bytes()
    ct_doc = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
        f'xmlns:r="{_NS_R}" '
        'xmlns:v="urn:schemas-microsoft-com:vml" '
        'xmlns:o="urn:schemas-microsoft-com:office:office">'
        '<w:body><w:p><w:r><w:object w:dxaOrig="2000" w:dyaOrig="1000">'
        '<v:shape id="Obj1" style="width:120pt;height:60pt">'
        '<v:imagedata r:id="rId1" o:title=""/>'
        "</v:shape></w:object></w:r></w:p></w:body></w:document>"
    )
    doc_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Relationships xmlns="{_REL_NS}">'
        f'<Relationship Id="rId1" Type="{_REL_IMAGE}" Target="media/image1.emf"/>'
        "</Relationships>"
    )
    types_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Types xmlns="{_CT_NS}">'
        '<Default Extension="rels" '
        'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Default Extension="emf" ContentType="image/x-emf"/>'
        f'<Override PartName="/word/document.xml" ContentType="{ct_doc}"/>'
        "</Types>"
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Relationships xmlns="{_REL_NS}">'
        f'<Relationship Id="rId1" Type="{_REL_DOC}" Target="word/document.xml"/>'
        "</Relationships>"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", types_xml)
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("word/document.xml", doc_xml)
        zf.writestr("word/_rels/document.xml.rels", doc_rels)
        zf.writestr("word/media/image1.emf", emf)

    doc = read_docx(buf.getvalue())
    blk = doc.main.blocks[0]
    assert isinstance(blk, WriterParagraph)
    pics = [it for it in blk.runs if isinstance(it, PictureItem)]
    assert len(pics) == 1
    assert pics[0].width == pytest.approx(120.0)
    assert pics[0].height == pytest.approx(60.0)
    assert pics[0].image_part == "word/media/image1.emf"
    assert doc.keep["source_pkg"].read_part(pics[0].image_part) == emf

    out_bytes = write_docx(doc)
    with zipfile.ZipFile(io.BytesIO(out_bytes), "r") as zf:
        out_doc_xml = zf.read("word/document.xml").decode("utf-8")
    assert "object" in out_doc_xml


def test_writer_wrap_square_first_line_indent_constraint(qapp) -> None:
    """The first-line indent counts from the paragraph, not from a float on its left (#934)."""
    para = WriterParagraph(
        p_pr=ParagraphProperties(
            ind=IndentProperties(left=0.0, first_line=24.0),
        ),
        runs=[TextItem(text="First line beside float", r_pr=RunProperties(sz=12.0))],
    )
    doc = Document()
    doc.main.blocks = [para]
    reindex(doc)
    sect = SectionProperties(
        pg_w=595.0,
        pg_h=842.0,
        ml=72.0,
        mr=72.0,
        mt=72.0,
        mb=72.0,
    )
    fb = FloatBox(
        x=72.0,
        y=72.0,
        w=140.0,
        h=100.0,
        wrap_mode=WrapMode.SQUARE,
        side=WrapSide.BOTH,
        dist=WrapDist(left=0.0, right=10.0, top=0.0, bottom=0.0),
    )
    layout = layout_paragraph(
        para,
        container_width=451.0,
        section_props=sect,
        doc=doc,
        float_boxes=[fb],
        y_offset=72.0,
        col_left=72.0,
    )
    assert layout.lines
    assert layout.lines[0].indent_left == pytest.approx(150.0)


def test_writer_canvas_print_mode_top_padding_14(qapp) -> None:
    """WriterCanvasView in PRINT mode starts page 0 at cur_y == 14.0."""
    doc = Document()
    view = WriterCanvasView(doc=doc)
    view.set_view_mode(ViewMode.PRINT)
    view.resize(800, 600)
    view._ensure_page_geom_cache()
    assert view._page_tops_cache
    assert view._page_tops_cache[0] == pytest.approx(14.0)


# ---------------------------------------------------------------------------
# Spreadsheet (Ledger) tests
# ---------------------------------------------------------------------------


def test_xlsx_zero_height_and_default_col_width_zero() -> None:
    """defaultColWidth='0' and zeroHeight='1' avoid div-by-zero and size only content rows."""
    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<sheetFormatPr defaultRowHeight="14.25" zeroHeight="1" defaultColWidth="0"/>'
        "<sheetData>"
        '<row r="1"/>'
        '<row r="2"/>'
        '<row r="3"><c r="A3" t="inlineStr"><is><t>Header</t></is></c></row>'
        '<row r="4"><c r="A4" s="1"/></row>'
        "</sheetData>"
        "</worksheet>"
    )
    wb = read_xlsx(_build_xlsx(sheet_xml))
    sheet = wb.sheets[0]
    geom = sheet.geometry
    assert geom.zero_height is True
    assert geom.default_row_height == 0
    assert geom.default_col_width == 0
    assert geom.find_col_at(5) == 0
    assert geom.find_row_at(5) == 2
    assert geom.row_size(0) == 0
    assert geom.row_size(2) > 0
    assert geom.row_size(3) > 30


def test_xlsx_auto_row_height_large_font_multiline_and_roundtrip() -> None:
    """Auto-fitted non-custom rows expand on load and save without spurious customHeight='1'."""
    styles_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<fonts count="2"><font><sz val="11"/><name val="等线"/></font>'
        '<font><sz val="36"/><name val="等线"/></font></fonts>'
        '<fills count="2">'
        '<fill><patternFill patternType="none"/></fill>'
        '<fill><patternFill patternType="gray125"/></fill>'
        "</fills>"
        '<borders count="1"><border/></borders>'
        '<cellStyleXfs count="1">'
        '<xf numFmtId="0" fontId="0" fillId="0" borderId="0"/>'
        "</cellStyleXfs>"
        '<cellXfs count="3">'
        '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
        '<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0"/>'
        '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0" applyAlignment="1">'
        '<alignment wrapText="1"/></xf>'
        "</cellXfs></styleSheet>"
    )
    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<sheetFormatPr defaultRowHeight="14.25"/>'
        "<sheetData>"
        '<row r="1"><c r="A1" s="1" t="inlineStr"><is><t>Title</t></is></c></row>'
        '<row r="2"><c r="A2" s="2" t="inlineStr"><is><t>L1\nL2\nL3</t></is></c></row>'
        '<row r="3" ht="30" customHeight="1">'
        '<c r="A3" t="inlineStr"><is><t>Fixed</t></is></c></row>'
        "</sheetData></worksheet>"
    )
    wb = read_xlsx(_build_xlsx(sheet_xml, styles_xml=styles_xml))
    sheet = wb.sheets[0]
    assert sheet.geometry.row_size(0) >= 48
    assert sheet.geometry.row_size(1) >= 48
    assert sheet.geometry.row_size(2) == 40
    assert 0 in sheet.extra["auto_row_heights"]
    assert 1 in sheet.extra["auto_row_heights"]
    assert 2 not in sheet.extra["auto_row_heights"]

    sheet.dirty = True
    saved = write_xlsx(wb)
    with zipfile.ZipFile(io.BytesIO(saved), "r") as zf:
        out_sheet = ET.fromstring(zf.read("xl/worksheets/sheet1.xml"))
    ns = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    rows = {int(el.attrib["r"]): el.attrib for el in out_sheet.findall(".//s:row", ns)}
    # the file gives these rows no height, so neither does the save (#875)
    assert "ht" not in rows[1] and "customHeight" not in rows[1]
    assert "ht" not in rows[2] and "customHeight" not in rows[2]
    assert "ht" in rows[3] and rows[3].get("customHeight") == "1"


def test_ledger_grid_viewport_uses_view_state_zoom_scale(qapp) -> None:
    """GridViewport falls back to view_state.zoom_scale when extra['zoom'] is absent."""
    sheet = SheetDataModel()
    sheet.view_state.zoom_scale = 85
    vp = GridViewport(sheet)
    vp._apply_sheet_view_state()
    assert vp.zoom == pytest.approx(0.85)


def test_excel_cjk_mdw_measurements() -> None:
    """宋体, 等线 and 微软雅黑 11pt all have Excel's 8px maximum digit width (#780)."""
    assert excel_mdw("等线", 11) == 8
    assert excel_mdw("宋体", 11) == 8
    assert excel_mdw("SimSun", 11) == 8
    assert excel_mdw("微软雅黑", 11) == 8
    # 宋体 digits are half an em: Excel 2010 draws a width of 9 at 12pt as 72px (#877)
    assert [excel_mdw("宋体", pt) for pt in (9, 10, 12, 14)] == [6, 7, 8, 10]


def test_flowchart_alternate_process_maps_to_round_rect() -> None:
    """flowChartAlternateProcess maps to roundRect in presentation and spreadsheet drawings."""
    alt_path = create_shape_path("flowChartAlternateProcess", 100.0, 40.0)
    rect_path = create_shape_path("rect", 100.0, 40.0)
    assert alt_path != rect_path

    sp_xml = (
        b'<xdr:sp xmlns:xdr="http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing" '
        b'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
        b'<xdr:nvSpPr><xdr:cNvPr id="1" name="Btn"/><xdr:cNvSpPr/></xdr:nvSpPr>'
        b'<xdr:spPr><a:prstGeom prst="flowChartAlternateProcess"><a:avLst/></a:prstGeom>'
        b"</xdr:spPr></xdr:sp>"
    )
    sp_el = vfs_et.fromstring(sp_xml)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("dummy.txt", b"ok")
    with zipfile.ZipFile(buf, "r") as zf:
        ctx = DrawingContext(zip_file=zf, rels={}, theme={})
        obj = parse_shape_element(sp_el, ctx)
    assert obj is not None
    assert obj.kind == "roundRect"
