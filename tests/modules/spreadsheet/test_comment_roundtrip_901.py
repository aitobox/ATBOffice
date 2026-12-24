# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Saving a sheet with comments keeps the place, size and formatting of the others (#901)."""

from __future__ import annotations

import io
import re
import zipfile

import pytest

from atboffice.modules.spreadsheet.io.xlsx_comments import note_shapes
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.sheet_model import SheetDataModel
from atboffice.modules.spreadsheet.models.structure import shift_rows
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.vfs.xml_tree import find_all_local, find_local, parse_lxml

FIXTURE = "tests/docs/excel/xlsx/poi__SimpleWithComments.xlsx"
B1, B2, B3 = (0, 1), (1, 1), (2, 1)


def _save(wb: WorkbookModel) -> bytes:
    out = io.BytesIO()
    write_xlsx(wb, out)
    return out.getvalue()


def _part(data: bytes, pattern: str) -> bytes:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        (name,) = [n for n in z.namelist() if re.fullmatch(pattern, n)]
        return z.read(name)


def _notes(data: bytes) -> dict[tuple[int, int], str]:
    return note_shapes(_part(data, r"xl/drawings/vmlDrawing\d+\.vml").decode())


def _elements(data: bytes) -> dict[str, object]:
    root = parse_lxml(_part(data, r"xl/comments\d+\.xml"))
    return {c.get("ref"): c for c in find_all_local(find_local(root, "commentList"), "comment")}


def _runs(element) -> list[tuple[str, bool]]:
    return [
        (find_local(r, "t").text, find_local(find_local(r, "rPr"), "b") is not None)
        for r in find_all_local(find_local(element, "text"), "r")
    ]


def _anchor(shape: str) -> list[int]:
    m = re.search(r"<x:Anchor>([^<]*)</x:Anchor>", shape)
    assert m, shape
    return [int(v) for v in m.group(1).split(",")]


@pytest.fixture
def original() -> bytes:
    with open(FIXTURE, "rb") as fh:
        return fh.read()


@pytest.fixture
def wb() -> WorkbookModel:
    return read_xlsx(FIXTURE)


def test_untouched_comments_keep_shape_and_rich_text(wb, original):
    wb.sheets[0].set_comment(2, 25, "new", author="Ann")
    saved = _save(wb)
    before, after = _notes(original), _notes(saved)
    assert {cell: after[cell] for cell in before} == before
    old, new = _elements(original), _elements(saved)
    assert list(new) == ["B1", "B2", "B3", "Z3"]
    for ref in old:
        assert _runs(new[ref]) == _runs(old[ref])
        assert _runs(new[ref])[0] == ("Yegor Kozlov:", True)


def test_new_comment_sits_beside_its_cell(wb):
    wb.sheets[0].set_comment(2, 25, "new", visible=True)
    shape = _notes(_save(wb))[(2, 25)]
    anchor = _anchor(shape)
    assert anchor[0] == 26 and anchor[2] == 1
    assert anchor[4] > anchor[0] and anchor[6] > anchor[2]
    assert "margin-left:" in shape and "<x:Visible/>" in shape


def test_note_shape_ids_stay_unique(wb):
    for c in range(5, 9):
        wb.sheets[0].set_comment(0, c, "x")
    vml = _part(_save(wb), r"xl/drawings/vmlDrawing\d+\.vml").decode()
    ids = re.findall(r'<v:shape id="([^"]+)"', vml)
    assert len(ids) == 7 == len(set(ids))


@pytest.mark.parametrize("cell", [(0, 0), (0, 16383), (1048575, 0), (1048575, 16383)])
def test_new_comment_at_the_sheet_corners_stays_on_the_sheet(cell):
    wb = WorkbookModel()
    wb.sheets[0].set_comment(*cell, "corner")
    c1, _x1, r1, _y1, c2, _x2, r2, _y2 = _anchor(_notes(_save(wb))[cell])
    assert 0 <= c1 < c2 < 16384 and 0 <= r1 < r2 < 1048576


def test_new_comment_skips_hidden_rows():
    wb = WorkbookModel()
    wb.sheets[0].geometry.hidden_rows.update(range(3, 500))
    wb.sheets[0].set_comment(2, 0, "x")
    anchor = _anchor(_notes(_save(wb))[(2, 0)])
    assert anchor[2] == 1 and anchor[6] >= 500


def test_edited_text_keeps_author_line_and_place(wb, original):
    wb.sheets[0].set_comment(*B3, "changed", author="Yegor Kozlov", visible=True)
    saved = _save(wb)
    assert _runs(_elements(saved)["B3"]) == [("Yegor Kozlov:", True), ("\nchanged", False)]
    assert _notes(saved)[B3] == _notes(original)[B3]
    assert read_xlsx(io.BytesIO(saved)).sheets[0].get_comment(*B3).text == "changed"


def test_new_author_replaces_the_author_line(wb):
    wb.sheets[0].set_comment(*B3, "third cell", author="Ann", visible=True)
    saved = _save(wb)
    assert _runs(_elements(saved)["B3"]) == [("Ann:", True), ("\nthird cell", False)]
    cm = read_xlsx(io.BytesIO(saved)).sheets[0].get_comment(*B3)
    assert (cm.author, cm.text) == ("Ann", "third cell")


def test_visibility_change_only_touches_visibility(wb, original):
    sheet = wb.sheets[0]
    sheet.comments[B1].visible = True
    sheet.comments[B3].visible = False
    saved = _save(wb)
    back = read_xlsx(io.BytesIO(saved)).sheets[0].comments
    assert back[B1].visible and not back[B2].visible and not back[B3].visible
    before, after = _notes(original), _notes(saved)
    for cell in (B1, B3):
        assert _anchor(after[cell]) == _anchor(before[cell])
        assert "margin-left:107.25pt" in after[cell]


def test_moved_comment_takes_its_box_along(wb, original):
    shift_rows(wb, wb.sheets[0], 0, 2)
    saved = _save(wb)
    before, after = _anchor(_notes(original)[B3]), _anchor(_notes(saved)[(4, 1)])
    assert after == [v + 2 if i in (2, 6) else v for i, v in enumerate(before)]
    assert _runs(_elements(saved)["B5"])[0] == ("Yegor Kozlov:", True)


def test_copied_comment_gets_its_own_shape(wb, original):
    sheet = wb.sheets[0]
    cm = sheet.comments[B3]
    sheet.set_comment(0, 0, cm.text, cm.author, cm.visible, cm.source)
    saved = _save(wb)
    after = _notes(saved)
    assert after[B3] == _notes(original)[B3]
    assert len({re.search(r'id="([^"]+)"', s).group(1) for s in after.values()}) == 4
    assert _runs(_elements(saved)["A1"])[0] == ("Yegor Kozlov:", True)


def test_deleted_then_new_comment_does_not_reuse_the_old_format(wb):
    sheet = wb.sheets[0]
    sheet.delete_comment(*B3)
    sheet.set_comment(*B3, "fresh")
    assert _runs(_elements(_save(wb))["B3"]) == []


def test_comment_ids_and_unknown_markup():
    """Ids stay with their comment; a copy, or a part that does not declare them, has none."""
    from atboffice.modules.spreadsheet.io.xlsx_comments import (
        attach_comment_sources,
        comments_part_xml,
    )

    xr = "http://schemas.microsoft.com/office/spreadsheetml/2014/revision"
    part = (
        '<comments xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
        ' xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"'
        f' mc:Ignorable="xr" xmlns:xr="{xr}"><authors><author>Ann</author></authors>'
        '<commentList><comment ref="A1" authorId="0" shapeId="0" xr:uid="{1}"><text><t>hi</t>'
        '</text><commentPr defaultSize="0"/></comment></commentList><extLst/></comments>'
    ).encode()
    sheet = SheetDataModel("S")
    sheet.set_comment(0, 0, "hi", "Ann")
    attach_comment_sources(sheet.comments, part, None)
    sheet.set_comment(5, 5, "hi", "Ann", source=sheet.comments[(0, 0)].source)
    out = comments_part_xml(part, sheet.comments)
    assert out.count(b"xr:uid=") == 1 and out.count(b"<commentPr") == 2
    assert b"<extLst/>" in out and b'Ignorable="xr"' in out
    assert b"uid" not in comments_part_xml(None, sheet.comments)
