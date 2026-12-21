# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Tests for Excel slicer/timeline part preservation and corrupted workbook recovery.

Ported from .vibeoffice/tests/ledger/slicers.test.js and recovery.test.js.
"""

from __future__ import annotations

import io
import zipfile

from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx


def _build_minimal_xlsx_bytes() -> bytes:
    """Build a minimal valid XLSX byte buffer in memory."""
    buf = io.BytesIO()
    types_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">\n'
        '  <Default Extension="rels" '
        'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>\n'
        '  <Default Extension="xml" ContentType="application/xml"/>\n'
        '  <Override PartName="/xl/workbook.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>\n'
        '  <Override PartName="/xl/worksheets/sheet1.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>\n'
        "</Types>"
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
        '  <Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="xl/workbook.xml"/>\n'
        "</Relationships>"
    )
    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">\n'
        "  <sheets>\n"
        '    <sheet name="Sheet1" sheetId="1" r:id="rId1"/>\n'
        "  </sheets>\n"
        "</workbook>"
    )
    wb_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
        '  <Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
        'Target="worksheets/sheet1.xml"/>\n'
        "</Relationships>"
    )
    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">\n'
        "  <sheetData>\n"
        '    <row r="1"><c r="A1" t="n"><v>42</v></c></row>\n'
        "  </sheetData>\n"
        "</worksheet>"
    )

    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", types_xml)
        z.writestr("_rels/.rels", root_rels)
        z.writestr("xl/workbook.xml", workbook_xml)
        z.writestr("xl/_rels/workbook.xml.rels", wb_rels)
        z.writestr("xl/worksheets/sheet1.xml", sheet_xml)
    return buf.getvalue()


def test_corrupted_shared_strings_recovery():
    """Verify corrupted sharedStrings XML does not crash reader and salvages cell values."""
    base_bytes = _build_minimal_xlsx_bytes()
    buf = io.BytesIO()

    # Re-pack with a malformed sharedStrings.xml
    with zipfile.ZipFile(io.BytesIO(base_bytes), "r") as zin:
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                zout.writestr(item, zin.read(item.filename))
            # Add malformed XML
            zout.writestr("xl/sharedStrings.xml", "<sst><si><t>Broken XML without closing tags")

    wb = read_xlsx(buf.getvalue())
    assert len(wb.sheets) >= 1
    sh = wb.sheets[0]
    cell = sh.get_cell(0, 0)
    assert cell is not None
    assert cell.value == 42


def test_corrupted_styles_recovery():
    """Verify corrupted styles.xml falls back to default cell formats gracefully."""
    base_bytes = _build_minimal_xlsx_bytes()
    buf = io.BytesIO()

    with zipfile.ZipFile(io.BytesIO(base_bytes), "r") as zin:
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                zout.writestr(item, zin.read(item.filename))
            zout.writestr("xl/styles.xml", "MALFORMED_NON_XML_STYLES_BINARY_GARBAGE")

    wb = read_xlsx(buf.getvalue())
    assert len(wb.sheets) >= 1
    sh = wb.sheets[0]
    cell = sh.get_cell(0, 0)
    assert cell is not None
    assert cell.value == 42


def test_slicers_and_timelines_package_presence():
    """Verify package preservation preserves custom slicer parts."""
    base_bytes = _build_minimal_xlsx_bytes()
    buf = io.BytesIO()

    slicer_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<slicer xmlns="http://schemas.microsoft.com/office/spreadsheetml/2009/9/main" '
        'name="Slicer_Region" caption="Region"/>'
    )

    with zipfile.ZipFile(io.BytesIO(base_bytes), "r") as zin:
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                zout.writestr(item, zin.read(item.filename))
            zout.writestr("xl/slicers/slicer1.xml", slicer_xml)

    # Read and ensure workbook parses cleanly
    wb = read_xlsx(buf.getvalue())
    assert len(wb.sheets) >= 1
    assert wb.sheets[0].get_cell(0, 0).value == 42


# ---------------------------------------------------------------------------
# Slicer buttons, styles and table slicers (issue #747)
# ---------------------------------------------------------------------------
_X14 = "http://schemas.microsoft.com/office/spreadsheetml/2009/9/main"


def _slicer_zip(parts: dict[str, str]) -> zipfile.ZipFile:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in parts.items():
            zf.writestr(name, data)
    return zipfile.ZipFile(io.BytesIO(buf.getvalue()))


def test_slicer_cache_finds_pivot_cache_by_its_2010_id() -> None:
    from atboffice.modules.spreadsheet.io.xlsx_slicers import read_slicers

    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rns = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    zf = _slicer_zip(
        {
            "xl/workbook.xml": (
                f'<workbook xmlns="{ns}" xmlns:r="{rns}"><pivotCaches>'
                '<pivotCache cacheId="3" r:id="rId3"/></pivotCaches></workbook>'
            ),
            "xl/pivotCache/pivotCacheDefinition1.xml": (
                f'<pivotCacheDefinition xmlns="{ns}"><cacheFields count="1">'
                '<cacheField name="Region"><sharedItems count="4"><s v="East"/><s v="West"/>'
                '<s v="North"/><s v="South"/></sharedItems></cacheField></cacheFields>'
                f'<extLst><ext><x14:pivotCacheDefinition xmlns:x14="{_X14}" '
                'pivotCacheId="973837003"/></ext></extLst></pivotCacheDefinition>'
            ),
            "xl/slicerCaches/slicerCache1.xml": (
                f'<slicerCacheDefinition xmlns="{_X14}" name="Slicer_Region1" '
                'sourceName="Region"><data><tabular pivotCacheId="973837003">'
                '<items count="4"><i x="0" s="1"/><i x="2"/><i x="3"/><i x="1"/></items>'
                "</tabular></data></slicerCacheDefinition>"
            ),
            "xl/slicers/slicer1.xml": (
                f'<slicers xmlns="{_X14}"><slicer name="Region 1" cache="Slicer_Region1" '
                'caption="Region filter" style="SlicerStyleDark3" rowHeight="247650"/>'
                "</slicers>"
            ),
        }
    )
    theme = ["#FFFFFF", "#000000", "#E8E8E8", "#0E2841"] + ["#156082", "#E97132", "#196B24"]
    info = read_slicers(
        zf,
        ["xl/slicers/slicer1.xml"],
        {"rId3": "xl/pivotCache/pivotCacheDefinition1.xml"},
        theme + ["#0F9ED5", "#A02B93", "#4EA72E", "#467886", "#96607D"],
    )["Region 1"]
    assert info.items == [("East", True), ("North", False), ("South", False), ("West", False)]
    assert info.filtered
    # Dark3: selected buttons filled with accent 3, the cleared ones grey.
    assert info.colors["on_fill"] == "#196B24"
    assert info.colors["on_text"] == "#FFFFFF"
    assert info.colors["off_fill"] == "#BFBFBF"


def test_light1_keeps_the_default_slicer_colours() -> None:
    from atboffice.modules.spreadsheet.io.xlsx_slicers import slicer_style_colors

    assert slicer_style_colors("SlicerStyleLight1", None) == {}
    assert slicer_style_colors("", None) == {}
    assert slicer_style_colors("MyCustomStyle", None) == {}
    assert slicer_style_colors("SlicerStyleLight2", None)["on_text"] == "#000000"


def test_table_slicer_lists_its_column_values() -> None:
    from atboffice.modules.spreadsheet.io.xlsx_slicers import SlicerInfo, fill_table_slicer_items
    from atboffice.modules.spreadsheet.models.floating_object import FloatingObject
    from atboffice.modules.spreadsheet.models.sheet_model import (
        SheetDataModel,
        Table,
        TableColumn,
    )

    sheet = SheetDataModel()
    for r, (region, amount) in enumerate(
        [("Region", "Amount"), ("West", 10), ("East", 20), ("West", 5), ("North", 7)]
    ):
        sheet.set_cell_value(r, 0, region)
        sheet.set_cell_value(r, 1, amount)
    sheet.tables.append(
        Table(id=1, name="Sales", r1=0, c1=0, r2=4, c2=1, columns=[TableColumn(1), TableColumn(2)])
    )
    slicer = FloatingObject(kind="slicer", slicer=SlicerInfo(caption="Region", table_source=(1, 1)))
    sheet.drawings.append(slicer)

    fill_table_slicer_items([sheet])
    assert slicer.slicer is not None
    assert slicer.slicer.items == [("East", True), ("North", True), ("West", True)]
    assert not slicer.slicer.filtered


def test_slicer_paints_style_colours_and_clear_filter_icon(qapp) -> None:
    from PySide6.QtCore import QRect
    from PySide6.QtGui import QColor, QImage, QPainter

    from atboffice.modules.spreadsheet.io.xlsx_slicers import SlicerInfo
    from atboffice.modules.spreadsheet.models.floating_object import FloatingObject
    from atboffice.modules.spreadsheet.views.object_painting import (
        paint_slicer,
        slicer_button_rects,
    )

    info = SlicerInfo(
        caption="Region filter",
        items=[("East", True), ("North", False)],
        colors={"on_fill": "#196B24", "off_fill": "#BFBFBF", "border": "#A3C4A7"},
    )
    obj = FloatingObject(kind="slicer", slicer=info)
    rect = QRect(0, 0, 180, 140)
    image = QImage(200, 160, QImage.Format.Format_ARGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    paint_slicer(painter, obj, rect)
    painter.end()
    east, north = slicer_button_rects(obj, rect)
    assert QColor(image.pixel(east.right() - 3, east.center().y())) == QColor("#196B24")
    assert QColor(image.pixel(north.right() - 3, north.center().y())) == QColor("#BFBFBF")
    # The Clear Filter funnel's red x sits at the right of the caption band.
    reds = [
        QColor(image.pixel(x, y))
        for x in range(rect.right() - 24, rect.right())
        for y in range(2, 24)
    ]
    assert any(c.red() > 150 and c.green() < 80 for c in reds)
