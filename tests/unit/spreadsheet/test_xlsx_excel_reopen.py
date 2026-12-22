# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Edits that made Ledger-saved workbooks fail to reopen in Excel (issue #737).

- a comment edit overwrote the sheet's VML part, deleting ActiveX / form-control shapes;
- a Strict OOXML package got Transitional parts and duplicate ``r:id`` attributes;
- a dirty save dropped formats the model folds together (``pivotButton``), ``<col style>``
  and ``<row s>``, expanded a ``<col min max>`` range into one record per column, and
  turned array formulas into plain ones;
- the header/footer dialog's ``&[页码]`` field names reached the file.
"""

from __future__ import annotations

import io
import re
import zipfile

from lxml import etree

from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_strict import to_strict
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.printing.header_footer import expand, normalize_field_codes
from atboffice.modules.spreadsheet.printing.setup import get_print_setup, set_print_setup

NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_PKG = "http://schemas.openxmlformats.org/package/2006/relationships"
STRICT_NS = "http://purl.oclc.org/ooxml/spreadsheetml/main"
STRICT_R = "http://purl.oclc.org/ooxml/officeDocument/relationships"

CT = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" '
    'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Default Extension="vml" '
    'ContentType="application/vnd.openxmlformats-officedocument.vmlDrawing"/>'
    '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-'
    'officedocument.spreadsheetml.sheet.main+xml"/>'
    '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-'
    'officedocument.spreadsheetml.worksheet+xml"/>'
    '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-'
    'officedocument.spreadsheetml.styles+xml"/>'
    "</Types>"
)

STYLES = (
    f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><styleSheet xmlns="{NS}">'
    '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font>'
    '<font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
    '<fills count="2"><fill><patternFill patternType="none"/></fill>'
    '<fill><patternFill patternType="gray125"/></fill></fills>'
    '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
    '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
    '<cellXfs count="3"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
    '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0" pivotButton="1"/>'
    '<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/>'
    "</cellXfs>"
    '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
    "</styleSheet>"
)

# One ActiveX-style shape (not a comment note) in the sheet's VML part.
VML = (
    '<xml xmlns:v="urn:schemas-microsoft-com:vml" xmlns:o="urn:schemas-microsoft-com:office:office"'
    ' xmlns:x="urn:schemas-microsoft-com:office:excel">'
    '<o:shapelayout v:ext="edit"><o:idmap v:ext="edit" data="1"/></o:shapelayout>'
    '<v:shapetype id="_x0000_t201" coordsize="21600,21600" o:spt="201"'
    ' path="m,l,21600r21600,l21600,xe"/>'
    '<v:shape id="CommandButton1" o:spid="_x0000_s1025" type="#_x0000_t201"'
    " style='position:absolute;width:72pt;height:24pt'>"
    '<o:lock v:ext="edit" rotation="t"/>'
    '<x:ClientData ObjectType="Pict"><x:SizeWithCells/><x:CF>Pict</x:CF></x:ClientData>'
    "</v:shape></xml>"
)


def _workbook() -> str:
    return (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="{NS}" '
        f'xmlns:r="{NS_R}"><sheets><sheet name="Sheet1" sheetId="1" r:id="rId1"/></sheets>'
        "</workbook>"
    )


def _sheet(body: str, tail: str = "", cols: str = "") -> str:
    return (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet xmlns="{NS}" '
        f'xmlns:r="{NS_R}">{cols}<sheetData>{body}</sheetData>{tail}</worksheet>'
    )


def _rels(*rels: tuple[str, str, str]) -> str:
    items = "".join(
        f'<Relationship Id="{i}" Type="{NS_R}/{t}" Target="{target}"/>' for i, t, target in rels
    )
    head = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    return f'{head}<Relationships xmlns="{NS_PKG}">{items}</Relationships>'


def _package(sheet_xml: str, sheet_rels: str | None = None, extra: dict | None = None) -> bytes:
    parts = {
        "[Content_Types].xml": CT,
        "_rels/.rels": _rels(("rId1", "officeDocument", "xl/workbook.xml")),
        "xl/workbook.xml": _workbook(),
        "xl/_rels/workbook.xml.rels": _rels(
            ("rId1", "worksheet", "worksheets/sheet1.xml"), ("rId2", "styles", "styles.xml")
        ),
        "xl/styles.xml": STYLES,
        "xl/worksheets/sheet1.xml": sheet_xml,
    }
    if sheet_rels:
        parts["xl/worksheets/_rels/sheet1.xml.rels"] = sheet_rels
    parts.update(extra or {})
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in parts.items():
            zf.writestr(name, data)
    return buf.getvalue()


def _activex_package() -> bytes:
    return _package(
        _sheet('<row r="1"><c r="A1"><v>1</v></c></row>', '<legacyDrawing r:id="rId3"/>'),
        _rels(("rId3", "vmlDrawing", "../drawings/vmlDrawing1.vml")),
        {"xl/drawings/vmlDrawing1.vml": VML},
    )


def _save(data: bytes, edit) -> dict[str, bytes]:
    wb = read_xlsx(data)
    edit(wb.sheets[0])
    out = write_xlsx(wb, source_opc=data)
    with zipfile.ZipFile(io.BytesIO(out)) as zf:
        return {n: zf.read(n) for n in zf.namelist()}


def _add_comment(sheet) -> None:
    sheet.set_cell_value(0, 25, "edited")
    sheet.set_comment(0, 25, "Ledger note", author="ATB")


def test_comment_edit_keeps_activex_vml_shapes() -> None:
    parts = _save(_activex_package(), _add_comment)
    vml = parts["xl/drawings/vmlDrawing1.vml"].decode()
    assert 'id="CommandButton1"' in vml and 'ObjectType="Pict"' in vml
    assert 'ObjectType="Note"' in vml
    ids = re.findall(r"_x0000_s(\d+)", vml)
    assert len(ids) == len(set(ids)), "new note shape reuses the ActiveX shape id"
    assert 'id="_x0000_t202"' in vml  # note shapetype added for the new shape
    assert vml.count("<legacyDrawing") == 0
    sheet = parts["xl/worksheets/sheet1.xml"].decode()
    assert sheet.count("<legacyDrawing") == 1  # the existing one, not a second


def test_deleting_comments_keeps_activex_vml_shapes() -> None:
    first = _save(_activex_package(), _add_comment)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in first.items():
            zf.writestr(name, data)
    parts = _save(buf.getvalue(), lambda s: s.comments.clear() or setattr(s, "dirty", True))
    vml = parts["xl/drawings/vmlDrawing1.vml"].decode()
    assert 'id="CommandButton1"' in vml
    assert 'ObjectType="Note"' not in vml
    assert "legacyDrawing" in parts["xl/worksheets/sheet1.xml"].decode()


def _strict(data: bytes) -> bytes:
    """The same package with Strict namespaces and relationship types."""
    src = zipfile.ZipFile(io.BytesIO(data))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name in src.namelist():
            raw = src.read(name)
            zf.writestr(name, to_strict(raw) if name.endswith((".xml", ".rels")) else raw)
    return buf.getvalue()


def test_strict_package_stays_strict_after_comment_edit() -> None:
    data = _strict(_activex_package())
    parts = _save(data, _add_comment)
    src = zipfile.ZipFile(io.BytesIO(data))
    # workbook.xml is unchanged: no Transitional r:id is added beside the Strict one
    assert parts["xl/workbook.xml"] == src.read("xl/workbook.xml")
    for name, raw in parts.items():
        if name.endswith((".xml", ".rels")) and name != "[Content_Types].xml":
            # VML drawings have no Strict relationship type; Excel keeps it Transitional.
            text = raw.decode("utf-8").replace(f"{NS_R}/vmlDrawing", "")
            assert "schemas.openxmlformats.org/spreadsheetml/2006/main" not in text, name
            assert "schemas.openxmlformats.org/officeDocument/2006/relationships" not in text, name
            etree.fromstring(raw)  # well formed, no duplicate attributes
    rels = parts["xl/worksheets/_rels/sheet1.xml.rels"].decode()
    assert f'Type="{STRICT_R}/comments"' in rels
    assert f"{STRICT_R}/vmlDrawing" not in rels
    assert f'Type="{NS_R}/vmlDrawing"' in rels
    assert parts["xl/comments1.xml"].decode().count(STRICT_NS) == 1
    assert read_xlsx(_zip(parts)).sheets[0].comments[(0, 25)].text == "Ledger note"


def _zip(parts: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in parts.items():
            zf.writestr(name, data)
    return buf.getvalue()


def _sheet_root(parts: dict[str, bytes]) -> etree._Element:
    return etree.fromstring(parts["xl/worksheets/sheet1.xml"])


def test_dirty_save_keeps_formats_the_model_folds_together() -> None:
    data = _package(
        _sheet('<row r="1"><c r="A1" s="1" t="inlineStr"><is><t>Region</t></is></c></row>')
    )
    parts = _save(data, lambda s: s.set_cell_value(5, 5, 1))
    cell = _sheet_root(parts).find(f".//{{{NS}}}c[@r='A1']")
    assert cell.get("s") == "1"  # the pivotButton format, not the plain one


def test_dirty_save_keeps_column_ranges_and_formats() -> None:
    cols = (
        '<cols><col min="1" max="1" width="2" customWidth="1" style="2"/>'
        '<col min="2" max="16384" width="9" style="2"/></cols>'
    )
    data = _package(_sheet('<row r="1"><c r="B1"><v>1</v></c></row>', cols=cols))
    parts = _save(data, lambda s: s.set_cell_value(5, 5, 1))
    col_els = _sheet_root(parts).findall(f".//{{{NS}}}col")
    assert len(col_els) == 2
    assert [(c.get("min"), c.get("max"), c.get("style")) for c in col_els] == [
        ("1", "1", "2"),
        ("2", "16384", "2"),
    ]


def test_dirty_save_keeps_row_formats() -> None:
    body = '<row r="1" s="2" customFormat="1"/><row r="2"><c r="A2"><v>1</v></c></row>'
    parts = _save(_package(_sheet(body)), lambda s: s.set_cell_value(5, 5, 1))
    row = _sheet_root(parts).find(f".//{{{NS}}}row[@r='1']")
    assert row is not None and row.get("s") == "2" and row.get("customFormat") == "1"


def test_dirty_save_keeps_array_formulas() -> None:
    body = '<row r="1"><c r="A1"><f t="array" ref="A1">SUM(B1:B2*C1:C2)</f><v>0</v></c></row>'
    parts = _save(_package(_sheet(body)), lambda s: s.set_cell_value(5, 5, 1))
    f = _sheet_root(parts).find(f".//{{{NS}}}c[@r='A1']/{{{NS}}}f")
    assert f.get("t") == "array" and f.get("ref") == "A1"


def test_edited_array_formula_is_written_plain() -> None:
    body = '<row r="1"><c r="A1"><f t="array" ref="A1">SUM(B1:B2*C1:C2)</f><v>0</v></c></row>'

    def edit(sheet) -> None:
        sheet.cells[(0, 0)].formula = "SUM(B1:B2)"
        sheet.dirty = True

    parts = _save(_package(_sheet(body)), edit)
    f = _sheet_root(parts).find(f".//{{{NS}}}c[@r='A1']/{{{NS}}}f")
    assert f.get("t") is None and f.text == "SUM(B1:B2)"


def test_bracketed_header_footer_fields_become_codes() -> None:
    assert normalize_field_codes("&CPage &[页码] of &[总页数]") == "&CPage &P of &N"
    assert normalize_field_codes("&[Page] &[File] &[Tab]") == "&P &F &A"
    assert normalize_field_codes("&[mystery]") == "&&[mystery]"
    assert expand("Page &[页码]", page=3, pages=5) == "Page 3"

    def edit(sheet) -> None:
        setup = get_print_setup(sheet)
        setup.footer = "&CPage &[页码]"
        set_print_setup(sheet, setup)

    parts = _save(_package(_sheet('<row r="1"><c r="A1"><v>1</v></c></row>')), edit)
    footer = _sheet_root(parts).find(f".//{{{NS}}}oddFooter")
    assert footer is not None and footer.text == "&CPage &P"
