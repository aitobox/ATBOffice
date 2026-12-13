# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Issue 605 (L29): row and column sizes in Excel units, accurate AutoFit."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication, QInputDialog

from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.excel_units import chars_to_px, px_to_chars
from atboffice.modules.spreadsheet.models.sheet_model import CellData
from atboffice.ui.shell.ledger_window import LedgerWindow


@pytest.fixture
def win(qapp: QApplication) -> Iterator[LedgerWindow]:
    w = LedgerWindow()
    w.resize(900, 600)
    w.show()
    w.set_modified(False)
    yield w
    w.set_modified(False)
    w.close()
    w.deleteLater()


def _answer(monkeypatch: pytest.MonkeyPatch, value: float, seen: list) -> None:
    def fake(_parent, _title, _label, current, *_a, **_k):
        seen.append(current)
        return value, True

    monkeypatch.setattr(QInputDialog, "getDouble", staticmethod(fake))


def test_unit_conversions() -> None:
    assert px_to_chars(64, 7) == 8.43
    assert chars_to_px(8.43, 7) == 64
    assert chars_to_px(0, 7) == 0


def test_column_width_dialog_uses_characters(
    win: LedgerWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    grid = win.spreadsheet_view.grid
    seen: list = []
    _answer(monkeypatch, 20, seen)
    grid.select_at(0, 2)
    grid.set_col_width_dialog()
    assert seen == [px_to_chars(64, grid.sheet_mdw())]  # the sheet font's characters
    assert grid.geometry_mapper.col_size(2) == chars_to_px(20, grid.sheet_mdw())
    grid.undo()
    assert grid.geometry_mapper.col_size(2) == 64


def test_row_height_dialog_uses_points(win: LedgerWindow, monkeypatch: pytest.MonkeyPatch) -> None:
    grid = win.spreadsheet_view.grid
    seen: list = []
    _answer(monkeypatch, 30, seen)
    grid.select_at(4, 0)
    grid.set_row_height_dialog()
    assert seen == [round(grid.geometry_mapper.default_row_height * 0.75, 2)]
    assert grid.geometry_mapper.row_size(4) == 40  # 30 pt


def test_standard_width_changes_the_default_and_round_trips(
    win: LedgerWindow, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    grid = win.spreadsheet_view.grid
    grid.geometry_mapper.set_col_width(0, 100)
    seen: list = []
    _answer(monkeypatch, 12, seen)
    grid.set_standard_col_width_dialog()
    assert seen == [px_to_chars(64, grid.sheet_mdw())]  # the sheet font's characters
    geo = grid.geometry_mapper
    assert geo.default_col_width == chars_to_px(12, grid.sheet_mdw())
    assert geo.col_size(5) == geo.default_col_width and geo.col_size(0) == 100
    assert 5 not in geo.custom_col_widths, "no explicit width is set"
    path = tmp_path / "w.xlsx"
    write_xlsx(win.spreadsheet_view.workbook, str(path))
    assert read_xlsx(str(path)).sheets[0].geometry.default_col_width == geo.default_col_width


def test_autofit_measures_formatted_text_with_the_cell_font(win: LedgerWindow) -> None:
    grid = win.spreadsheet_view.grid
    m = grid.model
    m.set_cell(2000, 1, CellData(value=1234567.891, format_code="#,##0.00"))
    m.set_cell(3, 1, CellData(value="short"))
    grid.autofit_columns([1])
    w_small = grid.geometry_mapper.col_size(1)
    m.set_cell(4, 1, CellData(value="x" * 120, font_size=20, bold=True))
    grid.autofit_columns([1])
    w_big = grid.geometry_mapper.col_size(1)
    assert w_small > 60, "row 2000 counts: used cells, not the first 500 rows"
    assert w_big > 500, "no 500 px cap"


def test_double_click_border_fits_and_is_undoable(win: LedgerWindow) -> None:
    grid = win.spreadsheet_view.grid
    grid.model.set_cell(0, 0, CellData(value="a much longer piece of text"))
    with grid.undoable_edit("col_width"):
        grid.autofit_columns(grid.cols_for_resize(0))
    assert grid.geometry_mapper.col_size(0) > 64
    grid.undo()
    assert grid.geometry_mapper.col_size(0) == 64
