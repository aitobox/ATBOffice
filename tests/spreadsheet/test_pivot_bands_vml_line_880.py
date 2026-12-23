# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""PivotTable bands on empty row-label cells, and VML lines (#880)."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
from PySide6.QtGui import QColor

from atboffice.modules.spreadsheet.io.xlsx_form_controls import _vml_lines, parse_form_controls
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import vml_has_non_note_shapes, write_xlsx
from atboffice.modules.spreadsheet.models.sheet_model import CellComment
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.modules.spreadsheet.view import SpreadsheetView

XLSX_DIR = Path(__file__).parents[1] / "docs" / "excel" / "xlsx"
PIVOT = XLSX_DIR / "openxml-sdk__RelationalPivotA4.xlsx"

LINE = (
    '<v:line id="Line 1" o:spid="_x0000_s1025" style="position:absolute;margin-left:2.25pt;'
    'margin-top:40.5pt;height:26.25pt;width:160.5pt;{flip}" filled="f" stroked="{stroked}">'
    '<v:stroke color="#FF0000"/><x:ClientData ObjectType="Shape">'
    "<x:Anchor>0,3,2,1,1,20,3,16</x:Anchor></x:ClientData></v:line>"
)
VML = (
    '<xml xmlns:v="urn:schemas-microsoft-com:vml" xmlns:o="urn:schemas-microsoft-com:office:office"'
    ' xmlns:x="urn:schemas-microsoft-com:office:excel">{body}</xml>'
)


def _with_line() -> bytes:
    """A workbook whose commented sheet's VML part also holds a line."""
    wb = WorkbookModel()
    wb.sheets[0].set_cell_value(0, 0, 1)
    wb.sheets[0].comments[(0, 0)] = CellComment(text="note", author="me")
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(write_xlsx(wb))) as src, zipfile.ZipFile(out, "w") as dst:
        for name in src.namelist():
            data = src.read(name)
            if name.endswith(".vml"):
                line = LINE.format(flip="", stroked="t").encode()
                data = data.replace(b"</xml>", line + b"</xml>")
            dst.writestr(name, data)
    return out.getvalue()


def _vml(data: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return "".join(z.read(n).decode() for n in z.namelist() if n.endswith(".vml"))


def test_vml_line_is_read_with_its_stroke_and_flip() -> None:
    (line,) = _vml_lines(VML.format(body=LINE.format(flip="flip:y", stroked="t")), 0)
    assert (line.kind, line.line_color, line.flip_h, line.flip_v) == (
        "line",
        "#FF0000",
        False,
        True,
    )
    assert (line.from_point.col, line.from_point.row) == (0, 2)
    assert (line.to_point.col, line.to_point.row, line.to_point.col_off) == (1, 3, 20)
    assert _vml_lines(VML.format(body=LINE.format(flip="", stroked="f")), 0) == []


def test_vml_line_is_drawn_across_its_cells(qapp) -> None:
    wb = read_xlsx(_with_line())
    assert [c.kind for c in wb.sheets[0].form_controls] == ["line"]
    view = SpreadsheetView(wb)
    view.resize(700, 500)
    view.show()
    qapp.processEvents()
    image = view.grid.viewport().grab().toImage()
    geo = wb.sheets[0].geometry
    x0, y0 = view.grid.row_header_width, view.grid.col_header_height
    top, bottom = y0 + geo.row_pos(2), y0 + geo.row_pos(4)
    red = [
        (x, y)
        for x in range(x0, x0 + geo.col_pos(2))
        for y in range(top, bottom)
        if image.pixelColor(x, y).red() > image.pixelColor(x, y).green() + 80
    ]
    view.close()
    assert red and max(red)[1] > min(red)[1] + 15  # runs down from left to right


def test_vml_line_and_comments_survive_each_other() -> None:
    wb = read_xlsx(_with_line())
    sheet = wb.sheets[0]
    sheet.comments[(3, 3)] = CellComment(text="second", author="me")
    sheet.dirty = True
    saved = write_xlsx(wb)
    assert "<v:line" in _vml(saved)
    assert len(read_xlsx(saved).sheets[0].comments) == 2

    wb = read_xlsx(_with_line())
    wb.sheets[0].comments.clear()
    wb.sheets[0].dirty = True
    saved = write_xlsx(wb)
    assert "<v:line" in _vml(saved)
    assert [c.kind for c in read_xlsx(saved).sheets[0].form_controls] == ["line"]


@pytest.mark.parametrize("body", ["<v:line id='a'/>", "<v:rect id='b'></v:rect>"])
def test_shapes_other_than_notes_are_recognised(body: str) -> None:
    assert vml_has_non_note_shapes(VML.format(body=body).encode())
    assert not vml_has_non_note_shapes(VML.format(body="").encode())


# ------------------------------------------------------------------ pivots


def test_pivot_bands_accents_and_gridlines_cover_the_row_labels(qapp) -> None:
    wb = read_xlsx(PIVOT.read_bytes())
    sheet = wb.sheets[0]
    (pivot,) = sheet.pivot_views
    accent = pivot.style.subheadings[1].font_color
    assert [pivot.cell_style(r, 6).font_color for r in (3, 5)] == [accent, accent]  # levels 1, 3
    assert pivot.cell_style(4, 6).font_color is None

    view = SpreadsheetView(wb)
    view.resize(1200, 500)
    view.show()
    qapp.processEvents()
    image = view.grid.viewport().grab().toImage()
    geo = sheet.geometry
    x0, y0 = view.grid.row_header_width, view.grid.col_header_height
    view.close()

    def pixel(r: int, c: int, dx: int = 8) -> QColor:
        return image.pixelColor(x0 + geo.col_pos(c) + dx, y0 + geo.row_pos(r) + 10)

    band = QColor(pivot.style.band1.fill)
    assert sheet.get_cell(2, 3) is None
    assert pixel(2, 3) == band  # an empty row-label cell of a banded row
    assert pixel(2, 3, dx=0) == band  # and no gridline between the cells
    assert pixel(3, 3, dx=0) == QColor("white")


def test_no_vml_part_gives_no_lines() -> None:
    wb = WorkbookModel()
    data = write_xlsx(wb)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert parse_form_controls(z, "xl/worksheets/sheet1.xml", []) == []
