# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Edits of an opened ``.xlsx`` reach the file when it is saved.

The writer copies the sheets of a workbook that is not marked as changed. Overtyping an
existing cell, or resizing a column, marked only the window, and the edit was lost.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtWidgets import QApplication

from atboffice.modules.spreadsheet.io.adapters import read_workbook, write_workbook
from atboffice.modules.spreadsheet.models.sheet_model import SheetDataModel
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.ui.shell.ledger_window import LedgerWindow


def _overtype(window: LedgerWindow) -> None:
    editor = window.spreadsheet_view.editor_controller
    editor.begin_edit(0, 0, initial_text="7")
    assert editor.commit()


def _paste(window: LedgerWindow) -> None:
    QApplication.clipboard().setText("7")
    window.spreadsheet_view.grid.paste()


def _resize_column(window: LedgerWindow) -> None:
    grid = window.spreadsheet_view.grid
    grid.geometry_mapper.set_col_width(0, 150)
    grid._record_entry(
        {
            "action": "col_resize",
            "targets": [0],
            "before_sizes": {0: 64},
            "after_sizes": {0: 150},
        }
    )


@pytest.mark.parametrize(
    ("edit", "state"),
    [
        (_overtype, lambda sheet: sheet.get_cell_value(0, 0) == 7),
        (_paste, lambda sheet: sheet.get_cell_value(0, 0) == 7),
        (
            lambda window: window._apply_font_family("Tinos"),
            lambda sheet: sheet.get_cell(0, 0).font_family == "Tinos",
        ),
        (
            lambda window: window.spreadsheet_view.grid.hide_selected_rows(),
            lambda sheet: 0 in sheet.geometry.hidden_rows,
        ),
        (_resize_column, lambda sheet: abs(sheet.geometry.col_size(0) - 150) <= 2),
    ],
    ids=["overtype", "paste", "font", "hide-row", "resize-column"],
)
def test_edit_of_an_opened_workbook_is_saved(
    qtbot,
    tmp_path: Path,
    edit: Callable[[LedgerWindow], Any],
    state: Callable[[SheetDataModel], bool],
) -> None:
    sheet = SheetDataModel(name="Data")
    sheet.set_cell_value(0, 0, "old")
    path = tmp_path / "book.xlsx"
    write_workbook(WorkbookModel(sheets=[sheet]), path)
    window = LedgerWindow()
    qtbot.addWidget(window)
    assert window.open_file(path)
    window.spreadsheet_view.selection.select_cell(0, 0)
    edit(window)
    assert state(window.spreadsheet_view.model)
    assert window.save_file()
    assert state(read_workbook(path).model.sheets[0])
