# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""calcPr, outlinePr and quotePrefix round-trip; .xls comments, links, names, panes (#595)."""

from __future__ import annotations

import io
import zipfile
from types import SimpleNamespace

from atboffice.modules.spreadsheet.io import xls_reader
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models import defined_names
from atboffice.modules.spreadsheet.models.sheet_model import CellData, SheetDataModel
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel


def _part(data: bytes, name: str) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return z.read(name).decode("utf-8")


def test_new_workbook_does_not_force_full_calc_on_load():
    xml = _part(write_xlsx(WorkbookModel()), "xl/workbook.xml")
    assert "<calcPr" in xml and "fullCalcOnLoad" not in xml


def test_manual_calculation_and_iteration_round_trip():
    wb = WorkbookModel()
    wb.extra["calc_pr"] = {"calcId": "191029", "calcMode": "manual", "iterate": "1"}
    back = read_xlsx(write_xlsx(wb))
    assert back.extra["calc_pr"]["calcMode"] == "manual"
    assert back.extra["calc_pr"]["iterate"] == "1"
    # Changing it on a workbook that came from a file rewrites calcPr in place.
    back.extra["calc_pr"]["calcMode"] = "auto"
    back.active_sheet.set_cell_value(0, 0, 1)
    again = read_xlsx(write_xlsx(back))
    assert again.extra["calc_pr"]["calcMode"] == "auto"
    assert again.extra["calc_pr"]["iterate"] == "1"


def test_calc_pr_precedes_pivot_caches():
    xml = _part(write_xlsx(WorkbookModel()), "xl/workbook.xml")
    assert xml.index("<calcPr") < xml.index("</workbook>")


def test_outline_pr_round_trip():
    wb = WorkbookModel()
    wb.active_sheet.extra["outline_pr"] = {"summaryBelow": "0", "summaryRight": "0"}
    data = write_xlsx(wb)
    assert '<outlinePr summaryBelow="0" summaryRight="0"/>' in _part(
        data, "xl/worksheets/sheet1.xml"
    )
    back = read_xlsx(data)
    assert back.active_sheet.extra["outline_pr"] == {"summaryBelow": "0", "summaryRight": "0"}


def test_quote_prefix_round_trip():
    wb = WorkbookModel()
    wb.active_sheet.set_cell(0, 0, CellData(value="0012", quote_prefix=True))
    wb.active_sheet.set_cell(1, 0, CellData(value="plain"))
    data = write_xlsx(wb)
    assert 'quotePrefix="1"' in _part(data, "xl/styles.xml")
    back = read_xlsx(data).active_sheet
    assert back.get_cell(0, 0).quote_prefix is True
    assert back.get_cell(0, 0).value == "0012"
    assert back.get_cell(1, 0).quote_prefix is False


def test_typed_apostrophe_keeps_text(qtbot):
    from atboffice.ui.shell.ledger_window import LedgerWindow

    win = LedgerWindow()
    qtbot.addWidget(win)
    ctrl = win.spreadsheet_view.editor_controller
    ctrl.begin_edit(0, 0)
    ctrl.in_cell_editor.setText("'007")
    assert ctrl.commit()
    cell = win.spreadsheet_view.model.get_cell(0, 0)
    assert cell.value == "007" and cell.quote_prefix
    ctrl.begin_edit(0, 0)
    assert ctrl.original_text == "'007"
    ctrl.cancel()


def test_xls_comments_links_and_freeze_panes():
    sheet = SimpleNamespace(
        cell_note_map={(1, 2): SimpleNamespace(text="Check", author="Ann")},
        hyperlink_map={
            (0, 0): SimpleNamespace(
                url_or_path="https://example.com", textmark=None, desc="Ex", quicktip=None
            )
        },
        panes_are_frozen=1,
        horz_split_pos=1,
        vert_split_pos=2,
    )
    model = SheetDataModel()
    xls_reader._import_sheet_extras(sheet, model)
    assert model.get_comment(1, 2).text == "Check"
    assert model.links[0]["target"] == "https://example.com"
    assert model.links[0]["ref"] == "A1"
    assert (model.freeze_rows, model.freeze_cols) == (1, 2)


def test_xls_names_import_cell_ranges_only():
    ref = SimpleNamespace(coords=(0, 1, 0, 3, 1, 2))
    good = SimpleNamespace(
        name="Sales", builtin=0, hidden=0, scope=-1, result=SimpleNamespace(value=[ref])
    )
    builtin = SimpleNamespace(
        name="Print_Area", builtin=1, hidden=0, scope=0, result=SimpleNamespace(value=[ref])
    )
    constant = SimpleNamespace(name="Rate", builtin=0, hidden=0, scope=-1, result=None)
    wb = WorkbookModel()
    xls_reader._import_names(SimpleNamespace(name_obj_list=[good, builtin, constant]), wb)
    names = defined_names.read(wb)
    assert [(n.name, n.ref) for n in names] == [("Sales", "Sheet1!$B$1:$B$3")]
