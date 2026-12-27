# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Dedicated chart sheets: saving, commands and view (#1150)."""

from __future__ import annotations

import re
import shutil
import zipfile
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication, QMessageBox

from atboffice.control.commands import get_command_bus
from atboffice.control.runtime import close_session, open_headless_session, save_session
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.custom_views import CustomView
from atboffice.modules.spreadsheet.view import SpreadsheetView
from atboffice.ui.styles.luna_2003 import current_theme_tokens
from atboffice.vfs.opc import SourcePackage

FIXTURE = Path(__file__).parents[2] / "docs/excel/craft/openxml-sdk__f73c5d3ccfd4__ChartSheet.xlsx"
CHART = "xl/chartsheets/sheet1.xml"
CHART_CT = "application/vnd.openxmlformats-officedocument.spreadsheetml.chartsheet+xml"


def _package(data: bytes) -> SourcePackage:
    return SourcePackage.from_bytes(data)


def _workbook_rels(package: SourcePackage) -> dict[str, tuple[str, str]]:
    return {
        rel.id: (rel.type.rsplit("/", 1)[-1], rel.target)
        for rel in package.get_relationships("xl/workbook.xml")
    }


@pytest.fixture()
def session(tmp_path: Path, qapp: QApplication):
    path = tmp_path / "ChartSheet.xlsx"
    shutil.copy(FIXTURE, path)
    opened = open_headless_session(path)
    yield opened
    close_session(opened.session_id)


def _run(session, name: str, params: dict, **kwargs):
    return get_command_bus().execute(session.session_id, name, params, **kwargs)


# -- saving --------------------------------------------------------------------------------


def test_chart_sheets_are_told_from_worksheets() -> None:
    workbook = read_xlsx(FIXTURE)
    assert [sheet.is_chartsheet for sheet in workbook.sheets] == [True, False, False, False]
    assert workbook.sheets[0].extra["sheet_kind"] == "chartsheet"


def test_an_edit_leaves_the_chart_sheet_as_it_was(session) -> None:
    result = _run(session, "ledger.cell.set_values", {"range": "Z1:AA1", "values": [["a", 2]]})
    assert result.ok, result.error
    assert result.data["sheet"] == "Sheet1"
    save_session(session)

    before, after = (
        SourcePackage.open(FIXTURE),
        SourcePackage.open(session.path),
    )
    assert after.read_part(CHART) == before.read_part(CHART)
    assert after.get_content_type(CHART) == CHART_CT
    rels = _workbook_rels(after)
    assert rels["rId1"] == ("chartsheet", "chartsheets/sheet1.xml")
    assert [target for _type, target in rels.values()].count("chartsheets/sheet1.xml") == 1
    assert b'r="Z1"' in after.read_part("xl/worksheets/sheet1.xml")
    assert set(before.parts()) <= set(after.parts())

    again = read_xlsx(session.path)
    assert again.active_sheet.name == "Chart1" and again.active_sheet.is_chartsheet
    assert len(again.active_sheet.drawings) == 1
    assert again.sheets[1].get_cell(0, 25).value == "a"


def test_changes_a_chart_sheet_can_hold_are_saved_in_its_schema() -> None:
    workbook = read_xlsx(FIXTURE)
    sheet = workbook.sheets[0]
    sheet.extra["tab_color"] = "#FF0000"
    sheet.view_state.zoom_scale = 120
    sheet.extra["print_setup"] = {
        **sheet.extra["print_setup"],
        "orientation": "landscape",
        "scale": 50,
        "center_h": True,
        "header": "&CTitle",
    }
    sheet.protection = {"enabled": True, "attrs": {"sheet": "1", "objects": "1", "password": "AB"}}
    sheet.dirty = workbook.dirty = True
    xml = _package(write_xlsx(workbook)).read_part(CHART).decode()

    order = [
        "sheetPr",
        "sheetViews",
        "sheetProtection",
        "pageMargins",
        "pageSetup",
        "headerFooter",
        "drawing",
    ]
    assert re.findall(r"<(\w+)", xml)[1:] and [xml.index(f"<{tag}") for tag in order] == sorted(
        xml.index(f"<{tag}") for tag in order
    )
    assert '<tabColor rgb="FFFF0000"/>' in xml
    assert 'zoomScale="120"' in xml and "zoomToFit" not in xml
    assert '<sheetProtection content="1" objects="1" password="AB"/>' in xml
    assert 'orientation="landscape"' in xml
    for alien in ("sheetData", "printOptions", "scale=", "cols", "dimension", 'sheet="1"'):
        assert alien not in xml

    again = read_xlsx(write_xlsx(workbook)).sheets[0]
    assert again.protection["enabled"]
    again_book = read_xlsx(write_xlsx(workbook))
    again_book.sheets[0].protection = None
    again_book.sheets[0].dirty = again_book.dirty = True
    assert b"sheetProtection" not in _package(write_xlsx(again_book)).read_part(CHART)


def test_a_deleted_chart_sheet_leaves_the_package() -> None:
    workbook = read_xlsx(FIXTURE)
    workbook.remove_sheet(0)
    package = _package(write_xlsx(workbook))
    assert not package.has_part(CHART)
    assert "chartsheet" not in {kind for kind, _target in _workbook_rels(package).values()}


def test_a_chart_sheet_that_is_not_from_the_file_is_written_as_one() -> None:
    workbook = read_xlsx(FIXTURE)
    for key in ("source_package", "xlsx_styles_part", "xlsx_style_deltas"):
        workbook.extra.pop(key, None)
    workbook._source_package = None
    data = write_xlsx(workbook)
    package = _package(data)
    assert package.get_content_type(CHART) == CHART_CT
    again = read_xlsx(data)
    assert again.sheets[0].is_chartsheet and again.sheets[0].drawings[0].kind == "chart"


def test_new_custom_views_do_not_put_worksheet_views_on_a_chart_sheet() -> None:
    workbook = read_xlsx(FIXTURE)
    workbook.extra["custom_views"] = [CustomView(name="v", active_sheet="Sheet1")]
    workbook.extra["custom_views_changed"] = True
    data = write_xlsx(workbook)
    assert _package(data).read_part(CHART) == SourcePackage.open(FIXTURE).read_part(CHART)


# -- commands ------------------------------------------------------------------------------

CELL_COMMANDS = [
    ("ledger.cell.set_values", {"range": "A1", "values": [[1]]}),
    ("ledger.cell.clear", {"range": "A1"}),
    ("ledger.cell.merge", {"range": "A1:B1"}),
    ("ledger.row.insert", {"row": 1}),
    ("ledger.data.autofilter", {"range": "A1:B2"}),
]


@pytest.mark.parametrize(("name", "params"), CELL_COMMANDS)
def test_a_cell_edit_of_a_chart_sheet_is_refused(session, name: str, params: dict) -> None:
    result = _run(session, name, {**params, "sheet": "Chart1"})
    assert not result.ok
    assert result.error.code == "invalid_params"
    assert result.error.detail["reason"] == "chartsheet"
    assert result.error.detail["sheets"] == ["Sheet1", "Sheet2", "Sheet3"]
    assert not session.workbook.sheets[0].cells


@pytest.mark.parametrize(("name", "params"), CELL_COMMANDS)
def test_without_a_sheet_the_first_worksheet_is_edited(session, name: str, params: dict) -> None:
    result = _run(session, name, params)
    assert result.ok, result.error
    assert result.data["sheet"] == "Sheet1"


def test_a_window_never_redirects_the_persons_edit(session, monkeypatch) -> None:
    monkeypatch.setattr(session, "_window", object())
    edit = ("ledger.cell.set_values", {"range": "A1", "values": [[1]]})
    assert not _run(session, *edit, origin="ui").ok
    assert not session.workbook.sheets[1].cells
    assert _run(session, *edit, origin="agent").data["sheet"] == "Sheet1"


# -- view ----------------------------------------------------------------------------------


@pytest.fixture()
def view(qapp: QApplication):
    shown = SpreadsheetView(read_xlsx(FIXTURE))
    shown.resize(1400, 900)
    shown.show()
    qapp.processEvents()
    yield shown
    shown.close()


def test_a_chart_sheet_shows_no_headers_and_no_gridlines(view, qapp) -> None:
    grid = view.grid
    assert grid.model.is_chartsheet
    assert (grid.row_header_width, grid.col_header_height) == (0, 0)
    image = grid.grab().toImage()
    desk = QColor(current_theme_tokens(grid).page_desk).name()
    chart = grid.object_layer.get_object_rect(grid.model.drawings[0])
    right = int((chart.right() + 12) * grid.zoom)
    column = {image.pixelColor(right, y).name() for y in range(5, 500)}
    assert column == {desk}

    view.set_active_sheet_index(1)
    qapp.processEvents()
    assert grid.row_header_width > 0 and grid.col_header_height > 0
    assert grid.show_headers and grid.show_grid_lines


def test_typing_on_a_chart_sheet_is_refused(view, qtbot, monkeypatch) -> None:
    told: list[str] = []
    monkeypatch.setattr(QMessageBox, "information", lambda *args: told.append(args[2]))
    grid = view.grid
    qtbot.keyClick(grid, Qt.Key.Key_5)
    assert not view.editor_controller.is_active
    qtbot.keyClick(grid, Qt.Key.Key_F2)
    assert not view.editor_controller.is_active
    qtbot.keyClick(grid, Qt.Key.Key_Delete)
    assert told and not grid.model.cells


def test_the_fixture_is_a_valid_zip_after_saving() -> None:
    from io import BytesIO

    with zipfile.ZipFile(BytesIO(write_xlsx(read_xlsx(FIXTURE)))) as package:
        assert package.testzip() is None
