# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Sparklines: files, commands, edits of the sheet and drawing (#970)."""

from __future__ import annotations

import io
import zipfile

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models import sparklines, structure
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.modules.spreadsheet.views.grid_viewport import GridViewport
from atboffice.modules.spreadsheet.views.sparkline_painting import paint_sparkline, values_of
from tests.spreadsheet.ledger_command_helpers import Book

SHEET = "xl/worksheets/sheet1.xml"
GROUPS = (
    '<extLst><ext uri="{OTHER}" xmlns:x15="urn:x"><x15:keep a="1"/></ext>'
    f'<ext uri="{sparklines.EXT_URI}" xmlns:x14="{sparklines.NS_X14}">'
    f'<x14:sparklineGroups xmlns:xm="{sparklines.NS_XM}">'
    '<x14:sparklineGroup manualMax="9" lineWeight="1.5" displayEmptyCellsAs="gap" markers="1" '
    'maxAxisType="custom">'
    '<x14:colorSeries theme="4" tint="-0.5"/><x14:colorMarkers rgb="FF00B050"/>'
    "<x14:sparklines><x14:sparkline><xm:f>Sheet1!A1:C1</xm:f><xm:sqref>D1</xm:sqref>"
    "</x14:sparkline><x14:sparkline><xm:f>Sheet1!A2:C2</xm:f><xm:sqref>D2</xm:sqref>"
    "</x14:sparkline></x14:sparklines></x14:sparklineGroup></x14:sparklineGroups></ext></extLst>"
)


def _part(data: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return z.read(SHEET).decode()


@pytest.fixture
def file_with_sparklines() -> bytes:
    wb = WorkbookModel()
    for r, row in enumerate(((1, 5, 3), (-2, 4, 6))):
        for c, value in enumerate(row):
            wb.sheets[0].set_cell_value(r, c, value)
    out = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(write_xlsx(wb))) as src,
        zipfile.ZipFile(out, "w") as dst,
    ):
        for name in src.namelist():
            body = src.read(name)
            if name == SHEET:
                body = body.replace(b"</worksheet>", GROUPS.encode() + b"</worksheet>")
            dst.writestr(name, body)
    return out.getvalue()


def _save(wb: WorkbookModel) -> str:
    wb.sheets[0].dirty = wb.dirty = True
    return _part(write_xlsx(wb))


def _found(sheet) -> list[tuple[str, str, str]]:
    return [(g.kind, i.source, i.cell) for g in sheet.sparklines for i in g.items]


def test_sparklines_of_a_file_are_read(file_with_sparklines) -> None:
    sheet = read_xlsx(file_with_sparklines).sheets[0]
    assert _found(sheet) == [
        ("line", "Sheet1!A1:C1", "D1"),
        ("line", "Sheet1!A2:C2", "D2"),
    ]
    group = sheet.sparklines[0]
    assert group.shown["colorMarkers"] == "#00B050" and group.shown["colorSeries"]


def test_an_edit_elsewhere_leaves_them_as_written(file_with_sparklines) -> None:
    wb = read_xlsx(file_with_sparklines)
    wb.sheets[0].set_cell_value(9, 9, "x")
    saved = _save(wb)
    for piece in ('<x15:keep a="1"/>', 'theme="4" tint="-0.5"', "<xm:f>Sheet1!A1:C1</xm:f>"):
        assert piece in saved


def test_inserted_rows_move_them_and_nothing_of_the_group_is_lost(file_with_sparklines) -> None:
    wb = read_xlsx(file_with_sparklines)
    structure.shift_rows(wb, wb.sheets[0], 1, 2)
    saved = _save(wb)
    assert '<x15:keep a="1"/>' in saved
    assert 'manualMax="9" lineWeight="1.5" displayEmptyCellsAs="gap" markers="1"' in saved
    assert '<x14:colorSeries theme="4" tint="-0.5"/>' in saved
    assert "<xm:f>Sheet1!A4:C4</xm:f><xm:sqref>D4</xm:sqref>" in saved
    assert "<xm:sqref>D2</xm:sqref>" not in saved
    structure.shift_rows(wb, wb.sheets[0], 0, -4)
    assert "sparkline" not in _save(wb) and '<x15:keep a="1"/>' in _save(wb)


def test_renaming_and_moving_follow(file_with_sparklines) -> None:
    wb = read_xlsx(file_with_sparklines)
    sheet = wb.sheets[0]
    structure.move_cells(wb, sheet, (0, 0, 0, 3), sheet, 5, 1)
    assert _found(sheet)[-1] == ("line", "Sheet1!B6:D6", "E6")
    structure.rename_sheet_refs(wb, "Sheet1", "My data")
    assert _found(sheet)[-1][1] == "'My data'!B6:D6"


def test_a_copied_sheet_is_saved_with_its_sparklines(file_with_sparklines) -> None:
    import copy

    wb = read_xlsx(file_with_sparklines)
    twin = copy.deepcopy(wb.sheets[0])
    wb.add_sheet(name="Copy", sheet=twin)
    assert _found(read_xlsx(write_xlsx(wb)).sheets[1]) == _found(wb.sheets[0])


def _book() -> Book:
    book = Book("Sheet1", "Other sheet")
    for r in range(3):
        for c in range(4):
            book.sheet().set_cell_value(r, c, (r + 1) * (c - 1))
    return book


def test_insert_makes_one_per_row_and_is_undoable() -> None:
    book = _book()
    done = book.ok("ledger.sparkline.insert", data="A1:D3", location="F1:F3", kind="win_loss")
    assert done["count"] == 3
    expected = [("win_loss", f"Sheet1!A{r}:D{r}", f"F{r}") for r in (1, 2, 3)]
    assert _found(book.sheet()) == expected and book.steps == 1
    book.undo()
    assert not book.sheet().sparklines
    book.redo()
    sheet = read_xlsx(write_xlsx(book.workbook)).sheets[0]
    assert _found(sheet) == expected
    assert sheet.sparklines[0].flag("negative")


def test_insert_by_column_from_another_sheet_and_replacing() -> None:
    book = _book()
    place = {"location": "A9:D9", "sheet": "Other sheet"}
    book.ok("ledger.sparkline.insert", data="Sheet1!$A$1:$D$3", kind="column", **place)
    other = book.sheet("Other sheet")
    assert _found(other)[1] == ("column", "Sheet1!B1:B3", "B9")
    book.ok("ledger.sparkline.insert", data="Sheet1!A1:D1", location="B9", sheet="Other sheet")
    assert len(_found(other)) == 4 and _found(other)[-1] == ("line", "Sheet1!A1:D1", "B9")
    assert book.ok("ledger.sparkline.clear", range="A9:B9", sheet="Other sheet")["count"] == 2
    assert [cell for _k, _s, cell in _found(other)] == ["C9", "D9"]
    book.undo()
    assert len(_found(other)) == 4


@pytest.mark.parametrize(
    ("data", "location"),
    [("A1:D3", "F1:G2"), ("A1:D3", "F1:F2"), ("A1:D3", "F1"), ("nonsense!", "F1"), ("A1:D1", "")],
)
def test_ranges_that_do_not_fit_are_refused(data: str, location: str) -> None:
    book = _book()
    assert book.error("ledger.sparkline.insert", data=data, location=location)
    assert not book.sheet().sparklines and book.steps == 0


def test_a_protected_sheet_refuses_sparklines() -> None:
    book = _book()
    book.sheet().protection = {"enabled": True, "attrs": {"sheet": "1", "objects": "1"}}
    error = book.error("ledger.sparkline.insert", data="A1:D1", location="F1")
    assert error["code"] == "protected"


def _drawn(kind: str, values: list[float | None], **attrs: str) -> QImage:
    image = QImage(80, 24, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    group = sparklines.new_group(kind)
    group.attrs |= attrs
    painter = QPainter(image)
    paint_sparkline(painter, group, values, QRectF(0, 0, 80, 24))
    painter.end()
    return image


def _is_white(image: QImage, x: int, y: int) -> bool:
    return image.pixelColor(x, y) == QColor("white")


def test_win_loss_shows_only_the_sign(qapp) -> None:
    image = _drawn("win_loss", [5.0, -0.1, 0.0, 300.0])
    columns = (12, 31, 50, 69)
    above = [not _is_white(image, x, 6) for x in columns]
    below = [not _is_white(image, x, 18) for x in columns]
    assert (above, below) == ([True, False, False, True], [False, True, False, False])
    assert image.pixelColor(12, 6) == QColor("#376092")
    assert image.pixelColor(31, 18) == QColor("#D00000")  # losses in the negative colour


def test_columns_grow_from_zero(qapp) -> None:
    image = _drawn("column", [4.0, 2.0, -4.0])
    assert not _is_white(image, 14, 4) and _is_white(image, 40, 4)
    assert not _is_white(image, 40, 11)
    assert _is_white(image, 66, 8) and not _is_white(image, 66, 20)


@pytest.mark.parametrize("values", [[], [None, None], [3.0], [2.0, 2.0], [None, 1.0, None, -1.0]])
@pytest.mark.parametrize("kind", list(sparklines.KINDS))
def test_odd_data_draws_without_error(qapp, kind: str, values: list[float | None]) -> None:
    _drawn(kind, values, displayXAxis="1", high="1", last="1", markers="1")


def test_values_leave_out_hidden_cells_and_keep_gaps() -> None:
    book = _book()
    sheet = book.sheet()
    sheet.cells.pop((0, 1))
    sheet.set_cell_value(0, 2, "text")
    group = sparklines.new_group("line")
    item = sparklines.Sparkline("Sheet1!A1:D1", "F1")
    assert values_of(group, item, book.workbook, sheet) == [-1.0, None, 0.0, 2.0]
    sheet.geometry.hidden_cols.add(3)
    assert values_of(group, item, book.workbook, sheet) == [-1.0, None, 0.0]


def test_the_grid_draws_them_on_screen_and_paper(qtbot) -> None:
    book = _book()
    book.ok("ledger.sparkline.insert", data="A1:D1", location="F1", kind="win_loss")
    grid = GridViewport(model=book.sheet())
    grid.workbook = book.workbook
    qtbot.addWidget(grid)
    grid.resize(600, 200)
    blue = QColor("#376092")

    def count(image: QImage) -> int:
        return sum(
            image.pixelColor(x, y) == blue
            for x in range(image.width())
            for y in range(min(60, image.height()))
        )

    assert count(grid.grab().toImage()) > 20
    paper = QImage(600, 60, QImage.Format.Format_RGB32)
    paper.fill(QColor("white"))
    painter = QPainter(paper)
    grid.paint_print_region(painter, 0, 1, 0, 6)
    painter.end()
    assert count(paper) > 20
