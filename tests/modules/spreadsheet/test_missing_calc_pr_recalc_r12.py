# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Workbooks that do not say which engine calculated them are calculated on opening (#1126)."""

from __future__ import annotations

import re
import zipfile
from io import BytesIO
from pathlib import Path

import pytest

from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.sheet_model import CellData
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel

CRAFT = Path(__file__).parents[2] / "docs/excel/craft"
PROFIT = CRAFT / "libreoffice__a0c883b8c6ae__tdf147955.xlsx"
CHARTS = CRAFT / "poi__880073bc86bc__LIBRE_OFFICE-128382-0.xlsx"
EXPECTED = {7: 892.75, 8: 892.75, 11: 130.25, 14: 762.5, 16: 10.98, 18: 751.52, 19: 751.52}


def _column_b(workbook: WorkbookModel) -> dict[int, float]:
    sheet = workbook.sheets[0]
    return {row: sheet.get_cell(row - 1, 1).value for row in EXPECTED}


def _stale_book(tmp_path: Path, calc_pr: str, formula: str = "A1*10") -> WorkbookModel:
    """A workbook whose B1 stores 999 instead of its result, with the given ``calcPr``."""
    book = WorkbookModel()
    book.sheets[0].set_cell_value(0, 0, 2)
    book.sheets[0].set_cell(0, 1, CellData(value=999, formula=formula))
    path = tmp_path / "stale.xlsx"
    with (
        zipfile.ZipFile(BytesIO(write_xlsx(book))) as source,
        zipfile.ZipFile(path, "w") as target,
    ):
        for name in source.namelist():
            data = source.read(name)
            if name == "xl/workbook.xml":
                data, found = re.subn(rb"<calcPr[^>]*/>", calc_pr.encode(), data)
                assert found == 1
            target.writestr(name, data)
    return read_xlsx(path)


def test_placeholder_results_are_replaced_on_opening() -> None:
    workbook = read_xlsx(PROFIT)
    assert _column_b(workbook) == pytest.approx(EXPECTED)
    assert workbook.dirty is False
    assert not any(sheet.dirty for sheet in workbook)


@pytest.mark.parametrize("calc_pr", ["", "<calcPr/>", '<calcPr iterateCount="100"/>'])
def test_a_file_without_an_engine_is_calculated(tmp_path: Path, calc_pr: str) -> None:
    assert _stale_book(tmp_path, calc_pr).sheets[0].get_cell(0, 1).value == 20


@pytest.mark.parametrize("calc_pr", ['<calcPr calcId="152511"/>', '<calcPr calcMode="manual"/>'])
def test_other_files_keep_the_results_they_store(tmp_path: Path, calc_pr: str) -> None:
    assert _stale_book(tmp_path, calc_pr).sheets[0].get_cell(0, 1).value == 999


@pytest.mark.parametrize("formula", ["[1]Sheet1!A1", "[1]Sheet1!B1+A1", "NOSUCHFUNCTION(A1)"])
def test_what_ledger_cannot_calculate_keeps_its_result(tmp_path: Path, formula: str) -> None:
    # The other workbook's Sheet1 is not the Sheet1 of this one.
    assert _stale_book(tmp_path, "", formula).sheets[0].get_cell(0, 1).value == 999


def test_a_failing_calculation_does_not_keep_the_file_closed(monkeypatch, caplog) -> None:
    def fail(self: WorkbookModel, force: bool = False) -> None:
        raise RecursionError

    monkeypatch.setattr(WorkbookModel, "recalculate", fail)
    assert read_xlsx(PROFIT).sheets[0].get_cell(6, 1).value == 0
    assert "could not be calculated" in caplog.text


def test_an_edit_after_opening_still_follows(tmp_path: Path) -> None:
    workbook = _stale_book(tmp_path, "")
    sheet = workbook.sheets[0]
    sheet.set_cell_value(0, 0, 3)
    workbook.recalculate_cells(sheet.name, [(0, 0)])
    assert sheet.get_cell(0, 1).value == 30


def test_saving_keeps_formulas_formats_and_results(tmp_path: Path) -> None:
    workbook = read_xlsx(PROFIT)
    path = tmp_path / "saved.xlsx"
    write_xlsx(workbook, path, PROFIT)
    with zipfile.ZipFile(PROFIT) as before, zipfile.ZipFile(path) as after:
        assert set(before.namelist()) <= set(after.namelist())
    again = read_xlsx(path)
    assert _column_b(again) == pytest.approx(EXPECTED)
    for key, cell in workbook.sheets[0].cells.items():
        saved = again.sheets[0].cells[key]
        assert (saved.formula, saved.format_code) == (cell.formula, cell.format_code)


def test_opening_leaves_the_charts_of_the_file_alone(tmp_path: Path) -> None:
    workbook = read_xlsx(CHARTS)
    charts = [d.chart_data for d in workbook.sheets[0].drawings if d.kind == "chart"]
    named = [c for c in charts if c and c.get("source")]
    assert named
    for chart in named:  # neither renamed after the interface language nor redrawn
        assert [s["name"] for s in chart["series"]] == [
            "Series 1",
            "Series 2",
            "Series 3",
            "Series 4",
        ]
    path = tmp_path / "saved.xlsx"
    write_xlsx(workbook, path, CHARTS)
    with zipfile.ZipFile(CHARTS) as before, zipfile.ZipFile(path) as after:
        parts = [n for n in before.namelist() if n.startswith("xl/charts/chart")]
        assert parts
        for part in parts:
            assert after.read(part) == before.read(part)
