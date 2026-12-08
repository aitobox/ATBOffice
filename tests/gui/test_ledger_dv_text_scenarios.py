# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#529: data validation rules, Text to Columns parsing, Scenario Manager."""

from __future__ import annotations

from collections.abc import Iterator
from unittest.mock import patch

import pytest
from PySide6.QtWidgets import QApplication, QDialog

from atboffice.modules.spreadsheet.dialogs.scenario_manager_dialog import (
    ScenarioManagerDialog,
    ScenarioValuesDialog,
)
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models import defined_names
from atboffice.modules.spreadsheet.models.sheet_model import CellData
from atboffice.modules.spreadsheet.models.validation import (
    DataValidation,
    get_list_items,
    set_rule,
    validate_cell_value,
)
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.modules.spreadsheet.tools.data_tools import parse_date_text, split_delimited
from atboffice.ui.shell.ledger_window import LedgerWindow


def _dv(kind: str, f1: str = "", f2: str = "", op: str = "between", rng=(0, 0, 0, 0)):
    dv = DataValidation(sqref="A1", ranges=[rng])
    dv.type = kind
    dv.operator = op
    dv.formula1 = f1
    dv.formula2 = f2
    return dv


@pytest.fixture
def wb(qapp: object) -> WorkbookModel:
    book = WorkbookModel()
    book.add_sheet("Lists")
    for i, fruit in enumerate(["Apple", "Pear", "Plum"]):
        book.sheets[1].cells[(i, 0)] = CellData(value=fruit)
    return book


def test_list_sources_on_other_sheets_and_names(wb: WorkbookModel) -> None:
    s = wb.sheets[0]
    dv = _dv("list", "=Lists!$A$1:$A$3")
    assert get_list_items(s, dv, 0, 0, wb) == ["Apple", "Pear", "Plum"]
    defined_names.set_name(wb, "Fruits", "Lists!$A$1:$A$2")
    s.data_validations = [_dv("list", "=Fruits")]
    assert validate_cell_value(s, 0, 0, "pear", wb)[0]
    assert not validate_cell_value(s, 0, 0, "Plum", wb)[0]


def test_date_time_and_custom_rules(wb: WorkbookModel) -> None:
    s = wb.sheets[0]
    s.data_validations = [_dv("date", "=DATE(2026,1,1)", "2026-12-31")]
    assert validate_cell_value(s, 0, 0, "2026-06-15", wb)[0]
    assert not validate_cell_value(s, 0, 0, "2027-01-02", wb)[0]
    assert not validate_cell_value(s, 0, 0, "not a date", wb)[0]

    s.data_validations = [_dv("time", "9:00", "17:00")]
    assert validate_cell_value(s, 0, 0, "12:30", wb)[0]
    assert not validate_cell_value(s, 0, 0, "18:00", wb)[0]

    s.cells[(0, 1)] = CellData(value=10)
    s.data_validations = [_dv("custom", "=A1<=B1", rng=(0, 0, 3, 0))]
    assert validate_cell_value(s, 0, 0, 7, wb)[0]
    assert not validate_cell_value(s, 0, 0, 11, wb)[0]
    s.cells[(2, 1)] = CellData(value=5)
    assert validate_cell_value(s, 2, 0, 3, wb)[0]  # relative: A3 <= B3
    assert not validate_cell_value(s, 2, 0, 6, wb)[0]


def test_new_rule_replaces_overlapping_cells(wb: WorkbookModel) -> None:
    s = wb.sheets[0]
    old = _dv("whole", "1", "9", rng=(0, 0, 4, 0))
    s.data_validations = [old]
    set_rule(s, [(1, 0, 2, 0)], _dv("decimal", "0", "1"))
    assert old.ranges == [(0, 0, 0, 0), (3, 0, 4, 0)]
    assert s.get_validation_at(1, 0).type == "decimal"
    set_rule(s, [(0, 0, 4, 0)], None)
    assert s.data_validations == []


def test_data_validation_command_is_undoable(qapp: QApplication) -> None:
    win = LedgerWindow()
    try:
        sheet = win.spreadsheet_view.model
        win.spreadsheet_view.selection.select_cell(0, 0)

        class FakeDialog:
            def __init__(self, *a: object, **k: object) -> None:
                pass

            def exec(self) -> bool:
                return True

            def get_data_validation(self) -> DataValidation:
                return _dv("whole", "1", "5")

        with patch(
            "atboffice.modules.spreadsheet.dialogs.data_validation_dialog.DataValidationDialog",
            FakeDialog,
        ):
            win.data_validation()
        assert sheet.get_validation_at(0, 0).type == "whole"
        win.spreadsheet_view.grid.undo()
        assert sheet.get_validation_at(0, 0) is None
    finally:
        win.set_modified(False)
        win.close()
        win.deleteLater()


def test_text_to_columns_parsing() -> None:
    assert split_delimited('a,"b,c",d', [","]) == ["a", "b,c", "d"]
    assert split_delimited('x,"say ""hi"""', [","]) == ["x", 'say "hi"']
    assert split_delimited("a,,b", [","]) == ["a", "", "b"]
    assert split_delimited("a,,b", [","], consecutive=True) == ["a", "b"]
    assert split_delimited("a 'b c'", [" "], qualifier="'") == ["a", "b c"]
    assert parse_date_text("2026-03-04", "YMD") == parse_date_text("03/04/2026", "MDY")
    assert parse_date_text("04.03.26", "DMY") == parse_date_text("2026/3/4", "YMD")
    assert parse_date_text("13/13/2026", "MDY") is None


def test_scenario_ranges_edit_show_and_xlsx(qapp: QApplication) -> None:
    wb = WorkbookModel()
    s = wb.sheets[0]
    s.cells[(1, 1)] = CellData(value=1)
    s.cells[(5, 1)] = CellData(formula="=SUM(B2:B4)")
    assert ScenarioManagerDialog.expand_cells("$B$2:$B$4,C1") == ["B2", "B3", "B4", "C1"]

    dlg = ScenarioManagerDialog(sheet_model=s, workbook_model=wb)
    dlg.scenarios = [
        {
            "name": "Best",
            "changing_cells": "$B$2:$B$4",
            "comment": "",
            "values": {"B2": "10", "B3": "20", "B4": "30"},
        }
    ]
    dlg._refresh_list()
    dlg.list_scenarios.setCurrentRow(0)
    dlg._on_show()
    assert s.get_cell_value(5, 1) == 60  # recalculated

    def values_exec(vd: ScenarioValuesDialog) -> QDialog.DialogCode:
        assert vd.values == {"B2": "10", "B3": "20", "B4": "30"}
        vd.values = {"B2": "1", "B3": "2", "B4": "3"}
        return QDialog.DialogCode.Accepted

    with (
        patch(
            "atboffice.modules.spreadsheet.dialogs.scenario_manager_dialog.AddScenarioDialog.exec",
            return_value=QDialog.DialogCode.Accepted,
        ),
        patch.object(ScenarioValuesDialog, "exec", values_exec),
        patch.object(ScenarioValuesDialog, "get_values", lambda vd: dict(vd.values)),
    ):
        dlg._on_edit()
    assert dlg.scenarios[0]["values"] == {"B2": "1", "B3": "2", "B4": "3"}
    dlg.deleteLater()

    s.extra["scenarios"] = dlg.scenarios
    back = read_xlsx(write_xlsx(wb)).sheets[0].extra["scenarios"]
    assert back[0]["name"] == "Best"
    assert back[0]["values"] == {"B2": "1", "B3": "2", "B4": "3"}
