# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Saving keeps each row's height as the file states it: fixed, cached or absent (#875)."""

from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path

import pytest

from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models import row_heights
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from tests.spreadsheet.ledger_command_helpers import Book

_ROWS = (
    '<row r="1" ht="33" customHeight="1"><c r="A1"><v>3</v></c></row>'
    '<row r="2" ht="20.3" thickTop="1"><c r="A2"><v>2</v></c></row>'
    '<row r="3"><c r="A3" t="inlineStr"><is><t>a\nb\nc</t></is></c></row>'
    '<row r="4"><c r="A4"><v>1</v></c></row>'
    '<row r="5" ht="30" hidden="1" customHeight="1"><c r="A5"><v>1</v></c></row>'
)


def _package(rows: str) -> bytes:
    """A workbook whose sheet data is replaced by ``rows``."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(write_xlsx(WorkbookModel()))) as src:
        with zipfile.ZipFile(out, "w") as dst:
            for name in src.namelist():
                data = src.read(name)
                if name == "xl/worksheets/sheet1.xml":
                    text, count = re.subn(
                        r"<sheetData>.*</sheetData>|<sheetData/>",
                        lambda _m: f"<sheetData>{rows}</sheetData>",
                        data.decode(),
                        flags=re.DOTALL,
                    )
                    assert count == 1
                    data = text.encode()
                dst.writestr(name, data)
    return out.getvalue()


def _load() -> WorkbookModel:
    return read_xlsx(_package(_ROWS))


def _saved(wb: WorkbookModel) -> dict[int, dict[str, str]]:
    """Height attributes of every row after a save that rewrites the sheet."""
    wb.sheets[0].dirty = True
    with zipfile.ZipFile(io.BytesIO(write_xlsx(wb))) as z:
        xml = z.read("xl/worksheets/sheet1.xml").decode()
    wanted = ("ht", "customHeight", "thickTop")
    out = {}
    for tag in re.findall(r"<row ([^>]*?)/?>", xml):
        attrs = dict(re.findall(r'(\w+)="([^"]*)"', tag))
        out[int(attrs["r"])] = {k: attrs[k] for k in wanted if k in attrs}
    return out


FIXED = {"ht": "33", "customHeight": "1"}
CACHED = {"ht": "20.3", "thickTop": "1"}


def test_each_kind_of_height_survives_a_save() -> None:
    wb = _load()
    geo = wb.sheets[0].geometry
    assert geo.row_size(2) > geo.default_row_height  # three lines: shown taller
    rows = _saved(wb)
    assert rows[1] == FIXED
    assert rows[2] == CACHED  # exact text, not rounded to pixels
    assert rows[3] == {}
    assert rows[4] == {}
    assert rows[5] == {"ht": "30", "customHeight": "1"}  # hidden rows keep their height


@pytest.mark.parametrize("row", [1, 2])
def test_resizing_a_row_makes_it_fixed_and_undo_restores_it(row: int) -> None:
    wb = _load()
    geo = wb.sheets[0].geometry
    before = geo.row_size(row)
    kept = _saved(wb)[row + 1]
    geo.set_row_height(row, 84)
    assert _saved(wb)[row + 1]["ht"] == "63"
    assert _saved(wb)[row + 1]["customHeight"] == "1"
    geo.set_row_height(row, before)
    assert _saved(wb)[row + 1] == kept


def test_autofit_height_is_saved_but_not_fixed() -> None:
    wb = _load()
    sheet = wb.sheets[0]
    sheet.geometry.set_row_height(0, 24)
    row_heights.record_autofit(sheet, 0, 24)
    assert _saved(wb)[1] == {"ht": "18"}


def test_heights_follow_inserted_and_deleted_rows() -> None:
    book = Book()
    sheet = book.sheet()
    for r, value in enumerate((3, 2, 1)):
        sheet.set_cell_value(r, 0, value)
    sheet.geometry.set_row_height(0, 27)
    row_heights.record_stored(sheet, 0, 27, "20.3", fixed=False)

    book.ok("ledger.row.insert", row=1, count=2)
    assert row_heights.height_attrs(sheet, 2) == ' ht="20.3"'
    assert row_heights.height_attrs(sheet, 0) == ""
    book.undo()
    assert row_heights.height_attrs(sheet, 0) == ' ht="20.3"'


def test_heights_follow_sorted_rows() -> None:
    book = Book()
    sheet = book.sheet()
    for r, value in enumerate((3, 2, 1)):
        sheet.set_cell_value(r, 0, value)
    sheet.geometry.set_row_height(0, 27)
    row_heights.record_stored(sheet, 0, 27, "20.3", fixed=False)

    book.ok("ledger.data.sort", range="A1:A3", keys=[{"column": "A"}])
    assert row_heights.height_attrs(sheet, 2) == ' ht="20.3"'
    assert row_heights.height_attrs(sheet, 0) == ""
    book.undo()
    assert row_heights.height_attrs(sheet, 0) == ' ht="20.3"'
    assert row_heights.height_attrs(sheet, 2) == ""


@pytest.mark.parametrize("name", ["openxml-sdk__NoExtDataB1.xlsx", "poi__49156.xlsx"])
def test_excel_workbooks_keep_every_row_height_attribute(name: str) -> None:
    """The workbooks of the audit: no ht added to rows 2-26, no customHeight to cached rows."""
    source = (Path(__file__).parents[1] / "docs" / "excel" / "xlsx" / name).read_bytes()
    wb = read_xlsx(source)
    for sheet in wb.sheets:
        sheet.dirty = True
    saved = write_xlsx(wb)

    def heights(data: bytes) -> tuple[set[str], dict[str, dict[str, str]]]:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            xml = z.read("xl/worksheets/sheet1.xml").decode()
            parts = set(z.namelist())
        rows = {}
        for tag in re.findall(r"<row ([^>]*?)/?>", xml):
            attrs = dict(re.findall(r'(\w+)="([^"]*)"', tag))
            found = {k: attrs[k] for k in ("ht", "customHeight", "hidden") if k in attrs}
            if found:
                rows[attrs["r"]] = found
        return parts, rows

    parts, rows = heights(source)
    saved_parts, saved_rows = heights(saved)
    assert saved_rows == rows
    assert parts <= saved_parts
