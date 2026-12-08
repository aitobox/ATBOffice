# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#527: charts edited in place, live cell refresh, wizard options, subtypes, XLSX refs."""

from __future__ import annotations

from collections.abc import Iterator
from unittest.mock import patch

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication, QDialog

from atboffice.modules.presentation.chart.model import ChartData
from atboffice.modules.presentation.chart.painter import ChartPainter
from atboffice.modules.spreadsheet.dialogs.chart_wizard import ChartWizardDialog
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models import structure
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.modules.spreadsheet.tools.chart_builder import build_chart_data, series_refs
from atboffice.modules.spreadsheet.views.object_layer import (
    AnchorType,
    CellAnchorPoint,
    FloatingObject,
)
from atboffice.ui.shell.ledger_window import LedgerWindow


def _fill(sheet: object) -> None:
    rows = [["Region", "Q1", "Q2"], ["East", 10, 20], ["West", 30, 40]]
    for r, row in enumerate(rows):
        for c, v in enumerate(row):
            sheet.set_cell_value(r, c, v)  # type: ignore[attr-defined]


def _chart(sheet: object, spec: dict) -> FloatingObject:
    obj = FloatingObject(
        id=1,
        name="Chart 1",
        kind="chart",
        anchor_type=AnchorType.TWO_CELL,
        from_point=CellAnchorPoint(col=4, row=1),
        to_point=CellAnchorPoint(col=10, row=12),
        chart_data=build_chart_data(spec, None, sheet),
    )
    sheet.drawings.append(obj)  # type: ignore[attr-defined]
    return obj


@pytest.fixture
def win(qapp: QApplication) -> Iterator[LedgerWindow]:
    w = LedgerWindow()
    w.set_modified(False)
    yield w
    w.set_modified(False)
    w.close()
    w.deleteLater()


def test_chart_follows_cell_changes_and_row_inserts(qapp: object) -> None:
    wb = WorkbookModel()
    sheet = wb.sheets[0]
    _fill(sheet)
    obj = _chart(sheet, {"type": "column", "data_range": "=Sheet1!$A$1:$C$3"})
    assert obj.chart_data["series"][0]["vals"] == [10.0, 30.0]
    obj.chart_data["series"][0]["color"] = "#123456"

    sheet.set_cell_value(1, 1, 99)
    wb.recalculate()
    assert obj.chart_data["series"][0]["vals"] == [99.0, 30.0]
    assert obj.chart_data["series"][0]["color"] == "#123456"  # formatting kept

    structure.shift_rows(wb, sheet, 0, 2)
    assert obj.chart_data["source"]["data_range"] == "=Sheet1!$A$3:$C$5"
    wb.recalculate()
    assert obj.chart_data["cats"] == ["East", "West"]


def test_wizard_options_and_subtypes_reach_the_chart(qapp: object) -> None:
    wb = WorkbookModel()
    sheet = wb.sheets[0]
    _fill(sheet)
    spec = {
        "type": "pie",
        "sub_type": "pie_exploded",
        "data_range": "=Sheet1!$A$1:$B$3",
        "legend_placement": "bottom",
        "data_labels": "category",
        "show_data_table": True,
        "show_x_axis": False,
    }
    data = build_chart_data(spec, wb, sheet)
    assert data["legend"] == "b"
    assert data["lblKind"] == "category"
    assert data["dataTable"] is True
    assert data["ax"]["c"]["delete"] is True
    assert data["series"][0]["expl"] == 25
    kinds = {
        ("line", "stacked_line"): "lineStacked",
        ("radar", "radar_markers"): "radarMarkers",
        ("column", "3d_clustered"): "col",
        ("scatter", "scatter_smooth"): "scatter",
    }
    for (t, sub), kind in kinds.items():
        d = build_chart_data({"type": t, "sub_type": sub, "data_range": "=A1:C3"}, wb, sheet)
        assert d["kind"] == kind
    assert build_chart_data({"type": "column", "sub_type": "3d_clustered"}, wb, sheet)["view3D"]
    smooth = build_chart_data({"type": "scatter", "sub_type": "scatter_smooth"}, wb, sheet)
    assert smooth["series"] == [] or smooth["series"][0]["smooth"]

    # Every variant paints without errors.
    img = QImage(400, 300, QImage.Format.Format_ARGB32)
    for kind_spec in [spec, *({"type": t, "sub_type": s} for t, s in kinds)]:
        full = {"data_range": "=Sheet1!$A$1:$C$3", **kind_spec}
        chart = ChartData.from_dict(build_chart_data(full, wb, sheet))
        p = QPainter(img)
        ChartPainter.paint_chart(p, chart, QRectF(0, 0, 400, 300))
        p.end()


def test_context_menu_edits_chart_in_place_with_undo(win: LedgerWindow) -> None:
    view = win.spreadsheet_view
    sheet = view.model
    _fill(sheet)
    obj = _chart(sheet, {"type": "column", "data_range": "=Sheet1!$A$1:$C$3"})
    view.object_layer.internal_objects = sheet.drawings

    def fake_exec(dlg: ChartWizardDialog) -> QDialog.DialogCode:
        assert dlg.current_step == 0
        assert dlg.edit_data_range.text() == "=Sheet1!$A$1:$C$3"
        dlg.list_types.setCurrentRow(2)  # line
        dlg.radio_leg_top.setChecked(True)
        dlg._on_finish()
        return QDialog.DialogCode.Accepted

    with patch.object(ChartWizardDialog, "exec", fake_exec):
        assert view.object_layer.open_chart_type_dialog(obj)
    assert len(sheet.drawings) == 1  # edited, not duplicated
    edited = sheet.drawings[0]
    assert edited.chart_data["kind"] == "line"
    assert edited.chart_data["legend"] == "t"
    assert win.is_modified

    view.grid.undo()
    assert sheet.drawings[0].chart_data["kind"] == "col"


def test_chart_options_step_opens_on_options(win: LedgerWindow) -> None:
    view = win.spreadsheet_view
    sheet = view.model
    _fill(sheet)
    obj = _chart(sheet, {"type": "column", "data_range": "=Sheet1!$A$1:$C$3", "title": "T"})
    seen = {}

    def fake_exec(dlg: ChartWizardDialog) -> QDialog.DialogCode:
        seen["step"] = dlg.current_step
        seen["title"] = dlg.edit_title.text()
        return QDialog.DialogCode.Rejected

    with patch.object(ChartWizardDialog, "exec", fake_exec):
        assert not view.object_layer.open_chart_options_dialog(obj)
    assert seen == {"step": 2, "title": "T"}


def test_chart_ranges_survive_xlsx_round_trip(qapp: object) -> None:
    wb = WorkbookModel()
    sheet = wb.sheets[0]
    _fill(sheet)
    obj = _chart(sheet, {"type": "column", "data_range": "=Sheet1!$A$1:$C$3"})
    refs = series_refs(obj.chart_data, wb, sheet)
    assert refs == {
        "cat": "Sheet1!$A$2:$A$3",
        "series": [
            {"name": "Sheet1!$B$1", "values": "Sheet1!$B$2:$B$3"},
            {"name": "Sheet1!$C$1", "values": "Sheet1!$C$2:$C$3"},
        ],
    }
    back = read_xlsx(write_xlsx(wb))
    bsheet = back.sheets[0]
    chart = bsheet.drawings[0].chart_data
    assert chart["source"]["custom_series"][0]["values"] == "=Sheet1!$B$2:$B$3"
    bsheet.set_cell_value(2, 2, 400)
    back.recalculate()
    assert bsheet.drawings[0].chart_data["series"][1]["vals"] == [20.0, 400.0]
    assert bsheet.drawings[0].chart_data["series"][1]["name"] == "Q2"
