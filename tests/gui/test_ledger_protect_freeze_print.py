# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#531: protection on every edit path, freeze panes, split pane, print, hyperlinks."""

from __future__ import annotations

from collections.abc import Iterator
from unittest.mock import patch

import pytest
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models import defined_names
from atboffice.modules.spreadsheet.models.sheet_model import CellData
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.modules.spreadsheet.printing.setup import get_print_setup, set_print_setup
from atboffice.modules.spreadsheet.views import grid_cell_commands
from atboffice.modules.spreadsheet.views.editor_controller import EditorMode
from atboffice.ui.shell.ledger_commands import centre_section, with_centre_section
from atboffice.ui.shell.ledger_window import LedgerWindow


@pytest.fixture
def win(qapp: QApplication) -> Iterator[LedgerWindow]:
    w = LedgerWindow()
    w.set_modified(False)
    yield w
    w.set_modified(False)
    w.close()
    w.deleteLater()


def _protect(sheet: object, **attrs: str) -> None:
    sheet.protection = {"enabled": True, "attrs": {"sheet": "1", **attrs}}  # type: ignore[attr-defined]


def test_locked_cells_block_every_editor_entry(win: LedgerWindow) -> None:
    view = win.spreadsheet_view
    sheet = view.model
    sheet.cells[(0, 0)] = CellData(value="locked")
    sheet.cells[(0, 1)] = CellData(value="open", locked=False)
    _protect(sheet)
    with patch.object(QMessageBox, "warning") as warn:
        view.editor_controller.begin_edit(0, 0, mode=EditorMode.EDIT)  # F2 / double-click
        assert not view.editor_controller.is_active
        view.selection.select_cell(0, 0)
        view.formula_bar.formula_input.setText("typed")  # Formula Bar
        assert not view.editor_controller.is_active
        view.grid.open_format_cells_dialog()  # Format Cells
    assert warn.call_count == 3
    assert sheet.get_cell_value(0, 0) == "locked"
    view.editor_controller.begin_edit(0, 1, mode=EditorMode.EDIT)
    assert view.editor_controller.is_active  # unlocked cells stay editable
    view.editor_controller.cancel()


def test_hidden_formulas_and_selection_flags(win: LedgerWindow) -> None:
    view = win.spreadsheet_view
    sheet = view.model
    sheet.cells[(0, 0)] = CellData(formula="=1+1", value=2, hidden=True)
    _protect(sheet, selectLockedCells="1")
    view.selection.select_cell(5, 5)
    view.grid.select_at(0, 0)  # locked cells cannot be selected
    assert view.selection.active_cell == (5, 5)
    sheet.cells[(3, 3)] = CellData(value=1, locked=False)
    view.grid.select_at(3, 3)
    assert view.selection.active_cell == (3, 3)
    view.selection.select_cell(0, 0)
    assert view.formula_bar.text() == ""  # hidden formula


def test_workbook_structure_protection_blocks_sheet_changes(win: LedgerWindow) -> None:
    view = win.spreadsheet_view
    view.workbook.extra["protection"] = {"lockStructure": "1"}
    bar = view.sheet_tab_bar
    with patch.object(QMessageBox, "information") as info:
        assert bar.insert_sheet() is None
        assert not bar.delete_sheet(0)
        bar.start_rename(0)
    assert info.call_count == 3 and len(view.workbook.sheets) == 1


def test_freeze_panes_commands(win: LedgerWindow) -> None:
    grid = win.spreadsheet_view.grid
    win.spreadsheet_view.selection.select_cell(2, 1)
    win.action_registry.trigger_action("freezePanes")
    assert (grid.freeze_rows, grid.freeze_cols) == (2, 1)
    assert win.is_modified
    win.action_registry.trigger_action("freezeTopRow")
    assert (grid.freeze_rows, grid.freeze_cols) == (1, 0)
    win.action_registry.trigger_action("freezeFirstCol")
    assert (grid.freeze_rows, grid.freeze_cols) == (0, 1)
    win.action_registry.trigger_action("unfreezePanes")
    assert (grid.freeze_rows, grid.freeze_cols) == (0, 0)


def test_split_pane_edits_and_shows_objects(win: LedgerWindow) -> None:
    view = win.spreadsheet_view
    assert view.toggle_split()
    pane = view.split_grid
    assert pane.editor_controller is not None and pane.object_layer is not None
    assert pane.history is view.grid.history
    pane.editor_controller.begin_edit(0, 0, mode=EditorMode.ENTER, initial_text="from pane")
    assert pane.editor_controller.commit()
    assert view.model.get_cell_value(0, 0) == "from pane"
    view.grid.undo()  # one shared history
    assert view.model.get_cell(0, 0) is None or view.model.get_cell_value(0, 0) is None
    view.toggle_split()


def test_header_footer_goes_to_page_setup(win: LedgerWindow) -> None:
    assert centre_section("&LLeft&CMid&RRight") == "Mid"
    assert with_centre_section("&LLeft&CMid", "New") == "&LLeft&CNew"
    with (
        patch(
            "atboffice.ui.shell.ledger_commands.HeaderFooterDialog.exec",
            return_value=QDialog.DialogCode.Accepted,
        ),
        patch(
            "atboffice.ui.shell.ledger_commands.HeaderFooterDialog.values",
            return_value=("Top &P", "Bottom"),
        ),
    ):
        win.ledger_commands.header_footer()
    setup = get_print_setup(win.spreadsheet_view.model)
    assert setup.header == "&CTop &P" and setup.footer == "&CBottom"


def test_print_area_and_titles_round_trip(qapp: object) -> None:
    wb = WorkbookModel()
    wb.add_sheet("Two Words")
    sheet = wb.sheets[1]
    sheet.set_cell_value(0, 0, 1)
    setup = get_print_setup(sheet)
    setup.print_area = (0, 0, 9, 3)
    setup.title_rows = (0, 1)
    setup.title_cols = (0, 0)
    set_print_setup(sheet, setup)
    data = write_xlsx(wb)
    names = {(d.name, d.local_sheet_id): d.ref for d in defined_names.read(wb)}
    assert names[("_xlnm.Print_Area", 1)] == "'Two Words'!$A$1:$D$10"
    back = get_print_setup(read_xlsx(data).sheets[1])
    assert back.print_area == (0, 0, 9, 3)
    assert back.title_rows == (0, 1) and back.title_cols == (0, 0)


def test_print_entire_workbook_prints_every_sheet(win: LedgerWindow, tmp_path: object) -> None:
    from PySide6.QtPrintSupport import QPrinter

    view = win.spreadsheet_view
    view.model.set_cell_value(0, 0, "one")
    view.workbook.add_sheet("S2")
    view.workbook.sheets[1].set_cell_value(0, 0, "two")
    printer = QPrinter()
    printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
    printer.setOutputFileName(str(tmp_path / "all.pdf"))  # type: ignore[operator]
    seen: list[str] = []

    def fake_render(_p, _g, sheet, *_a, **_k):  # noqa: ANN001, ANN202
        seen.append(sheet.name)
        assert not _k.get("show_margins")

    win._preview_show_margins = True  # a preview setting must not reach paper
    with patch("atboffice.modules.spreadsheet.printing.render.render_sheet", fake_render):
        win._print_all_sheets = True
        win.render_to_printer(printer)
        win._print_all_sheets = False
    assert seen == ["Sheet1", "S2"]
    assert view.workbook.active_sheet_index == 0


def test_click_follows_internal_and_external_links(
    win: LedgerWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    view = win.spreadsheet_view
    grid = view.grid
    view.workbook.add_sheet("Data")
    view.set_active_sheet_index(0)
    view.model.links = [
        {"r": 0, "c": 0, "location": "Data!B3"},
        {"r": 1, "c": 0, "target": "https://example.com"},
    ]
    assert grid.open_hyperlink(0, 0)
    assert view.workbook.active_sheet_index == 1
    assert view.selection.active_cell == (2, 1)
    view.set_active_sheet_index(0)
    opened: list[str] = []
    monkeypatch.setattr(grid_cell_commands, "open_url", lambda u: opened.append(u) or True)
    assert view.grid.open_hyperlink(1, 0)
    assert opened == ["https://example.com"]
