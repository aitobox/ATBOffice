# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Cases found in the review of Epic #900."""

from __future__ import annotations

import io
import re
import time
import zipfile
from collections.abc import Callable

import pytest

from atboffice.modules.spreadsheet.io.xlsx_comments import (
    attach_comment_sources,
    comments_part_xml,
    note_shapes,
    vml_text,
)
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models import excel_units, structure, tracked_changes
from atboffice.modules.spreadsheet.models import workbook_links as links
from atboffice.modules.spreadsheet.models.edit_ranges import OPENED, EditRange, is_open
from atboffice.modules.spreadsheet.models.sheet_model import (
    CellData,
    RichTextRun,
    SheetDataModel,
    SheetGeometry,
)
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.modules.spreadsheet.views.page_geometry import paged_geometry
from atboffice.vfs.xml_tree import parse_lxml

NOTES = "tests/docs/excel/xlsx/poi__SimpleWithComments.xlsx"
CHART = "tests/docs/excel/xlsx/openxml-sdk__NoExtDataB1.xlsx"
VML = "xl/drawings/vmlDrawing1.vml"
SHEET_RELS = "xl/worksheets/_rels/sheet1.xml.rels"
SHEET = "xl/worksheets/sheet1.xml"
B1, B3 = (0, 1), (2, 1)


def _save(wb: WorkbookModel) -> bytes:
    out = io.BytesIO()
    write_xlsx(wb, out)
    return out.getvalue()


def _with_parts(path: str, change: Callable[[dict[str, bytes]], None]) -> bytes:
    with zipfile.ZipFile(path) as z:
        parts = {n: z.read(n) for n in z.namelist()}
    change(parts)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, data in parts.items():
            z.writestr(name, data)
    return out.getvalue()


def _parts(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return {n: z.read(n) for n in z.namelist()}


# -- notes ----------------------------------------------------------------------------------


def _openpyxl_prefixes(parts: dict[str, bytes]) -> None:
    vml = parts[VML].decode()
    vml = re.sub(r"<xml[^>]*>", "<xml>", vml).replace("v:ext=", "ext=")
    for prefix, uri in (("v", "vml"), ("o", "office:office"), ("x", "office:excel")):
        vml = re.sub(
            rf"<{prefix}:(\w+)",
            rf'<n{prefix}:\1 xmlns:n{prefix}="urn:schemas-microsoft-com:{uri}"',
            vml,
        )
        vml = vml.replace(f"</{prefix}:", f"</n{prefix}:")
    parts[VML] = re.sub(r"\bo:(\w+)=", r"\1=", vml).encode()


def _single_quotes(parts: dict[str, bytes]) -> None:
    parts[VML] = parts[VML].replace(b'ObjectType="Note"', b"ObjectType='Note'")


@pytest.mark.parametrize("change", [_openpyxl_prefixes, _single_quotes])
def test_notes_of_other_programs_are_not_doubled(change) -> None:
    wb = read_xlsx(io.BytesIO(_with_parts(NOTES, change)))
    assert wb.sheets[0].comments[B3].visible
    wb.sheets[0].set_comment(*B1, "changed")
    vml = _parts(_save(wb))[VML]
    parse_lxml(vml)  # well formed
    assert sorted(note_shapes(vml_text(vml))) == [(0, 1), (1, 1), (2, 1)]
    assert vml.count(b"<v:shape ") == 3
    assert vml.count(b"107.25pt") >= 2


HEADER_VML = (
    b'<xml xmlns:v="urn:schemas-microsoft-com:vml" '
    b'xmlns:o="urn:schemas-microsoft-com:office:office" '
    b'xmlns:x="urn:schemas-microsoft-com:office:excel">'
    b'<v:shape id="LH" type="#t"></v:shape></xml>'
)


def _with_header_picture(first: bool, notes: bool = True):
    def change(parts: dict[str, bytes]) -> None:
        parts["xl/drawings/vmlDrawing9.vml"] = HEADER_VML
        rel = (
            b'<Relationship Id="rId9" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
            b'relationships/vmlDrawing" Target="../drawings/vmlDrawing9.vml"/>'
        )
        rels = parts[SHEET_RELS]
        if not notes:
            rels = re.sub(rb"<Relationship .*(?=</Relationships>)", b"", rels, flags=re.DOTALL)
            del parts[VML], parts["xl/comments1.xml"]
            parts[SHEET] = re.sub(rb"<legacyDrawing [^>]*>", b"", parts[SHEET])
        at = rels.index(b"<Relationship ") if first and notes else rels.index(b"</Relationships>")
        parts[SHEET_RELS] = rels[:at] + rel + rels[at:]
        ns = b"http://schemas.openxmlformats.org/officeDocument/2006/relationships"
        hf = b'<legacyDrawingHF xmlns:r="' + ns + b'" r:id="rId9"/>'
        parts[SHEET] = parts[SHEET].replace(b"</worksheet>", hf + b"</worksheet>")

    return change


@pytest.mark.parametrize("first", [True, False])
def test_a_header_picture_does_not_get_the_notes(first: bool) -> None:
    wb = read_xlsx(io.BytesIO(_with_parts(NOTES, _with_header_picture(first))))
    sheet = wb.sheets[0]
    assert sheet.comments[B3].visible and sheet.comments[B3].source.shape
    sheet.delete_comment(*B1)
    parts = _parts(_save(wb))
    assert parts["xl/drawings/vmlDrawing9.vml"] == HEADER_VML
    assert sorted(note_shapes(parts[VML].decode())) == [(1, 1), (2, 1)]


def test_a_first_comment_beside_a_header_picture() -> None:
    wb = read_xlsx(io.BytesIO(_with_parts(NOTES, _with_header_picture(False, notes=False))))
    wb.sheets[0].set_comment(*B1, "new", visible=True)
    data = _save(wb)
    parts = _parts(data)
    assert parts["xl/drawings/vmlDrawing9.vml"] == HEADER_VML
    assert re.search(rb"<(\w+:)?legacyDrawing ", parts[SHEET])
    assert read_xlsx(io.BytesIO(data)).sheets[0].comments[B1].visible


def test_prefixes_named_in_requires_stay_declared() -> None:
    part = (
        b'<comments xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        b'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" xmlns:v2="urn:v2">'
        b'<authors><author/></authors><commentList><comment ref="A1" authorId="0"><text><t>a</t>'
        b'</text><mc:AlternateContent><mc:Choice Requires="v2"/><mc:Fallback/>'
        b"</mc:AlternateContent></comment></commentList></comments>"
    )
    sheet = SheetDataModel("S")
    sheet.set_comment(0, 0, "a")
    attach_comment_sources(sheet.comments, part, None)
    assert b'xmlns:v2="urn:v2"' in comments_part_xml(None, sheet.comments)


# -- charts -----------------------------------------------------------------------------------


def test_a_changed_chart_is_saved_and_an_unchanged_one_is_carried() -> None:
    wb = read_xlsx(CHART)
    sheet = wb.sheets[0]
    before = _parts(open(CHART, "rb").read())
    sheet.set_cell_value(60, 0, 1)
    carried = _parts(_save(wb))
    assert all(carried[n] == d for n, d in before.items() if n.startswith("xl/charts/"))
    chart = next(d for d in sheet.drawings if d.kind == "chart")
    chart.chart_data = {**chart.chart_data, "legend": "none"}
    back = read_xlsx(io.BytesIO(_save(wb))).sheets[0]
    assert [d for d in back.drawings if d.kind == "chart"][0].chart_data["legend"] == "none"


def test_links_in_charts_and_rules_follow_a_broken_link() -> None:
    numbers = {1: None, 2: 1}
    c = 'xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart"'
    cache = '<c:ptCount val="1"/><c:pt idx="0"><c:v>7</c:v></c:pt>'
    chart = (
        f"<c:ser {c}><c:tx><c:strRef><c:f>[1]D!$A$1</c:f><c:strCache>{cache}</c:strCache>"
        f"</c:strRef></c:tx><c:val><c:numRef><c:f>[1]D!$A$1:$A$3</c:f><c:numCache>{cache}"
        "</c:numCache></c:numRef></c:val><c:cat><c:numRef><c:f>'[2]E F'!A1</c:f></c:numRef></c:cat>"
        "</c:ser>"
    )
    out = links.renumber_part(chart.encode(), numbers).decode()
    assert "<c:tx><c:v>7</c:v></c:tx>" in out
    assert "<c:val><c:numLit>" in out and "'[1]E F'!A1" in out
    rules = b"<w><c><f>[2]D!A1</f></c><cfRule><formula>[2]D!A1</formula></cfRule>"
    rules += b"<dataValidation><formula1>[1]D!A1</formula1></dataValidation></w>"
    out = links.renumber_part(rules, numbers).decode()
    assert "<f>[2]D!A1</f>" in out  # cells were changed with the link
    assert "<formula>[1]D!A1</formula>" in out and "<formula1>#REF!</formula1>" in out
    assert links.renumber_part(b"<w><f>A1</f></w>", numbers) is None


# -- Page Layout view ---------------------------------------------------------------------------


def test_paging_a_sheet_with_a_width_on_every_column_is_quick() -> None:
    geo = SheetGeometry()
    geo.custom_col_widths.update(dict.fromkeys(range(16384), 70))
    geo.custom_row_heights.update(dict.fromkeys(range(20000), 25))
    start = time.perf_counter()
    paged = paged_geometry(geo, [0, 37], [0, 9], (650.0, 930.0), (149, 197))
    assert paged.find_col_at(paged.col_pos(16000)) == 16000
    assert paged.find_row_at(paged.row_pos(19000)) == 19000
    assert time.perf_counter() - start < 1.0  # was quadratic


# -- Track Changes ------------------------------------------------------------------------------


def _track(sheet: SheetDataModel) -> None:
    sheet.change_base = tracked_changes.snapshot(sheet)


def test_undo_neither_stops_nor_starts_tracking() -> None:
    wb = WorkbookModel()
    sheet = wb.sheets[0]
    sheet.set_cell_value(3, 0, "a")
    untracked = structure.capture(wb)
    structure.shift_rows(wb, sheet, 0, 1)
    _track(sheet)
    structure.restore(wb, untracked)
    assert sheet.change_base is not None and not list(tracked_changes.changes(sheet))
    tracked = structure.capture(wb)
    sheet.change_base = None
    structure.restore(wb, tracked)
    assert sheet.change_base is None


def test_rejecting_brings_rich_text_back(qapp) -> None:
    from atboffice.modules.spreadsheet.commands.changes import ChangesParams, reject
    from atboffice.modules.spreadsheet.commands.session import LedgerSession

    session = LedgerSession(model=WorkbookModel())
    sheet = session.workbook.sheets[0]
    runs = [RichTextRun("aa "), RichTextRun("bold", bold=True)]
    sheet.set_cell(0, 0, CellData(value="aa bold", rich_runs=runs))
    _track(sheet)
    sheet.set_cell(0, 0, CellData(value="zz"))
    assert reject(session, ChangesParams()) == {"rejected": 1}
    cell = sheet.get_cell(0, 0)
    assert cell.value == "aa bold" and [r.bold for r in cell.rich_runs] == [None, True]


# -- the rest -------------------------------------------------------------------------------------


def test_an_opened_range_needs_its_new_password() -> None:
    sheet = SheetDataModel("S")
    old = EditRange("r", [(0, 0, 0, 0)], {"hashValue": "a"})
    sheet.edit_ranges = [old]
    sheet.extra[OPENED] = {old.key}
    assert is_open(sheet, 0, 0)
    sheet.edit_ranges = [EditRange("r", [(0, 0, 9, 9)], {"hashValue": "b"})]
    assert not is_open(sheet, 0, 0)


@pytest.mark.parametrize("scale", [1.0, 1.25, 1.5, 1.75, 2.0])
def test_unmeasured_fonts_keep_their_default_width(monkeypatch, scale: float) -> None:
    monkeypatch.setattr(excel_units, "_screen_scale", scale)
    mdw = excel_units.excel_mdw("Cambria", 11)
    assert excel_units.default_col_px(mdw, None, None) == 64
