# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Row heights, column widths and shape labels that differed from Excel 2010 (issue #744).

- merged cells grew their rows on load, though Excel leaves merges out of a row's
  automatic height;
- Calibri columns used an 8px maximum digit width where Excel uses 7px, so every column
  was ~14% wider and pushed later columns off screen;
- shape labels with ``<a:bodyPr wrap="none">`` were wrapped and clipped in the shape.
"""

from __future__ import annotations

import io
import zipfile

from atboffice.modules.spreadsheet.io.xlsx_drawing_shapes import (
    DrawingContext,
    first_shape_element,
    parse_shape_element,
)
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import _object_xml
from atboffice.modules.spreadsheet.models.excel_units import default_col_px, excel_mdw
from atboffice.modules.spreadsheet.models.floating_object import FloatingObject
from atboffice.vfs import etree as vfs_et

NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_PKG = "http://schemas.openxmlformats.org/package/2006/relationships"
NS_XDR = "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing"
NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"

CT = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" '
    'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-'
    'officedocument.spreadsheetml.sheet.main+xml"/>'
    '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-'
    'officedocument.spreadsheetml.worksheet+xml"/>'
    '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-'
    'officedocument.spreadsheetml.styles+xml"/>'
    "</Types>"
)

# Font 1 is 24pt: a lone cell in it grows its row; inside a merge it must not.
STYLES = (
    f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><styleSheet xmlns="{NS}">'
    '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font>'
    '<font><sz val="24"/><name val="Calibri"/></font></fonts>'
    '<fills count="2"><fill><patternFill patternType="none"/></fill>'
    '<fill><patternFill patternType="gray125"/></fill></fills>'
    '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
    '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
    '<cellXfs count="2"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
    '<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/>'
    "</cellXfs>"
    '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
    "</styleSheet>"
)


def _rels(*rels: tuple[str, str, str]) -> str:
    items = "".join(
        f'<Relationship Id="{i}" Type="{NS_R}/{t}" Target="{target}"/>' for i, t, target in rels
    )
    head = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    return f'{head}<Relationships xmlns="{NS_PKG}">{items}</Relationships>'


def _package(sheet_body: str, tail: str = "") -> bytes:
    parts = {
        "[Content_Types].xml": CT,
        "_rels/.rels": _rels(("rId1", "officeDocument", "xl/workbook.xml")),
        "xl/workbook.xml": (
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="{NS}" '
            f'xmlns:r="{NS_R}"><sheets><sheet name="Sheet1" sheetId="1" r:id="rId1"/>'
            "</sheets></workbook>"
        ),
        "xl/_rels/workbook.xml.rels": _rels(
            ("rId1", "worksheet", "worksheets/sheet1.xml"), ("rId2", "styles", "styles.xml")
        ),
        "xl/styles.xml": STYLES,
        "xl/worksheets/sheet1.xml": (
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet xmlns="{NS}" '
            f'xmlns:r="{NS_R}"><sheetData>{sheet_body}</sheetData>{tail}</worksheet>'
        ),
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in parts.items():
            zf.writestr(name, data)
    return buf.getvalue()


def test_merged_cells_do_not_grow_their_rows() -> None:
    data = _package(
        '<row r="1"><c r="A1" s="1" t="inlineStr"><is><t>Big</t></is></c></row>'
        '<row r="3"><c r="A3" s="1" t="inlineStr"><is><t>Merged</t></is></c></row>'
        '<row r="4"><c r="A4" s="0"/></row>',
        '<mergeCells count="1"><mergeCell ref="A3:B4"/></mergeCells>',
    )
    sheet = read_xlsx(data).sheets[0]
    normal = sheet.geometry.row_size(1)
    assert sheet.geometry.row_size(0) > normal  # a lone 24pt cell still grows its row
    assert sheet.geometry.row_size(2) == normal
    assert sheet.geometry.row_size(3) == normal


def test_calibri_columns_match_excel_pixel_widths() -> None:
    mdw = excel_mdw("Calibri", 11)
    assert mdw == 7
    # Excel 2010's default 8.43-character Calibri 11 column is 64 pixels.
    assert default_col_px(mdw, None, 8) == 64


def _shape_xml(body_pr: str) -> bytes:
    return (
        f'<xdr:twoCellAnchor xmlns:xdr="{NS_XDR}" xmlns:a="{NS_A}">'
        "<xdr:from><xdr:col>1</xdr:col><xdr:colOff>0</xdr:colOff>"
        "<xdr:row>1</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:from>"
        "<xdr:to><xdr:col>2</xdr:col><xdr:colOff>0</xdr:colOff>"
        "<xdr:row>2</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:to>"
        '<xdr:sp><xdr:nvSpPr><xdr:cNvPr id="2" name="Label"/><xdr:cNvSpPr/></xdr:nvSpPr>'
        '<xdr:spPr><a:prstGeom prst="roundRect"><a:avLst/></a:prstGeom></xdr:spPr>'
        f"<xdr:txBody>{body_pr}<a:lstStyle/>"
        "<a:p><a:r><a:t>库房分区</a:t></a:r></a:p></xdr:txBody>"
        "</xdr:sp><xdr:clientData/></xdr:twoCellAnchor>"
    ).encode()


def _parse_shape(body_pr: str) -> FloatingObject:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("dummy.txt", b"ok")
    ctx = DrawingContext(zip_file=zipfile.ZipFile(io.BytesIO(buf.getvalue())), rels={}, theme={})
    try:
        sp_el = first_shape_element(vfs_et.fromstring(_shape_xml(body_pr)))
        assert sp_el is not None
        obj = parse_shape_element(sp_el, ctx)
    finally:
        ctx.zip_file.close()
    assert obj is not None
    return obj


def test_shape_label_wrap_none_is_read_kept_and_written() -> None:
    unwrapped = _parse_shape('<a:bodyPr wrap="none" anchor="ctr"/>')
    assert unwrapped.text_wrap is False
    assert _parse_shape('<a:bodyPr anchor="ctr"/>').text_wrap is True

    restored = FloatingObject.from_dict(unwrapped.to_dict())
    assert restored.text_wrap is False

    xml = _object_xml(restored, {}, {})
    assert 'wrap="none"' in xml
    restored.text_wrap = True
    assert 'wrap="none"' not in _object_xml(restored, {}, {})
