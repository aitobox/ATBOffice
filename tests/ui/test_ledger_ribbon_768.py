# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Excel 2010 Ribbon and Backstage controls left from #742 (#768).

Page Layout > Background, View > Custom Views, Ruler, New Window and Save
Workspace, File > Save & Send, and the contextual-tab additions.
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
from PySide6.QtCore import QBuffer, QByteArray, QIODevice
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

from atboffice.core.settings import AppSettings
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models import custom_views as cv
from atboffice.modules.spreadsheet.models.sheet_background import background_of
from atboffice.modules.spreadsheet.models.sheet_model import SheetDataModel
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.ui.shell.ledger_window import LedgerWindow
from tests.spreadsheet.ledger_command_helpers import Book


@pytest.fixture(autouse=True)
def _reset_theme_settings():
    AppSettings.reset_instance()
    yield
    AppSettings.reset_instance()


def _png(color: str = "#FF0000", size: int = 8) -> bytes:
    img = QImage(size, size, QImage.Format.Format_ARGB32)
    img.fill(QColor(color))
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(data.data())


def _spec_cmds(spec) -> set[str]:
    cmds: set[str] = set()

    def walk(items) -> None:
        for item in items:
            if isinstance(item, str):
                cmds.add(item)
            elif getattr(item, "cmd", ""):
                cmds.add(item.cmd)

    for tab in spec.tabs:
        for grp in tab.groups:
            walk(grp.items)
    for cset in spec.contextual:
        for tab in cset.tabs:
            for grp in tab.groups:
                walk(grp.items)
    return cmds


def test_controls_left_from_742_are_on_the_ribbon(qapp: QApplication) -> None:
    win = LedgerWindow()
    try:
        win.set_theme("blue", style="ribbon")
        spec = win.ribbon_bar.spec
        cmds = _spec_cmds(spec)
        wired = {"sheetBackground", "customViews", "viewRuler", "newWindow", "saveWorkspace"}
        assert wired <= cmds, sorted(wired - cmds)
        for aid in wired | {"saveAndSend"}:
            assert win.action_registry.get_action(aid) is not None, aid
        assert "saveAndSend" in spec.file_actions
        menu = win.action_registry.get_action("saveAndSend").menu()
        assert menu is not None and len(menu.actions()) == 2
        # contextual quick wins
        assert {"chart_by_row", "chart_by_col", "draw_group", "data_pivottable"} <= cmds
    finally:
        win.close()


# -- Page Layout > Background ---------------------------------------------------------


def test_background_command_sets_undoes_and_rejects_non_images(tmp_path: Path) -> None:
    pic = tmp_path / "tile.png"
    pic.write_bytes(_png())
    book = Book()
    book.ok("ledger.sheet.background", image_path=str(pic))
    bg = background_of(book.sheet())
    assert bg is not None and bg["mime"] == "image/png"
    book.undo()
    assert background_of(book.sheet()) is None
    book.redo()
    assert background_of(book.sheet()) is not None
    book.ok("ledger.sheet.background", image_path="")
    assert background_of(book.sheet()) is None

    junk = tmp_path / "notes.txt"
    junk.write_text("hello", encoding="utf-8")
    assert book.error("ledger.sheet.background", image_path=str(junk))["code"] == ("invalid_params")


def test_background_is_blocked_on_a_protected_sheet(tmp_path: Path) -> None:
    pic = tmp_path / "tile.png"
    pic.write_bytes(_png())
    book = Book()
    book.ok("ledger.protect.sheet", sheet="Sheet1")
    assert book.error("ledger.sheet.background", image_path=str(pic))["code"] == "protected"


def test_background_round_trips_as_a_worksheet_picture(tmp_path: Path) -> None:
    pic = tmp_path / "tile.png"
    data = _png("#00FF00")
    pic.write_bytes(data)
    book = Book()
    book.ok("ledger.sheet.background", image_path=str(pic))
    buf = io.BytesIO()
    write_xlsx(book.workbook, buf)
    with zipfile.ZipFile(io.BytesIO(buf.getvalue())) as z:
        sheet_xml = z.read("xl/worksheets/sheet1.xml").decode("utf-8")
        assert "<picture " in sheet_xml
        rels = z.read("xl/worksheets/_rels/sheet1.xml.rels").decode("utf-8")
        assert "relationships/image" in rels
    back = read_xlsx(buf.getvalue())
    bg = background_of(back.sheets[0])
    assert bg is not None and bg["data"] == data

    # Deleting it and saving over the loaded file drops the reference.
    from atboffice.modules.spreadsheet.models.sheet_background import set_background

    set_background(back.sheets[0], None)
    out = io.BytesIO()
    write_xlsx(back, out, source_opc=buf.getvalue())
    with zipfile.ZipFile(io.BytesIO(out.getvalue())) as z:
        assert "<picture" not in z.read("xl/worksheets/sheet1.xml").decode("utf-8")
    assert background_of(read_xlsx(out.getvalue()).sheets[0]) is None


def test_background_is_tiled_under_the_cells(qtbot, tmp_path: Path) -> None:
    from atboffice.modules.spreadsheet.models.sheet_background import set_background
    from atboffice.modules.spreadsheet.view import SpreadsheetView

    sheet = SheetDataModel("Bg")
    set_background(sheet, {"data": _png("#00FF00", 16), "mime": "image/png"})
    view = SpreadsheetView(workbook=WorkbookModel(sheets=[sheet]))
    qtbot.addWidget(view)
    view.resize(600, 400)
    view.show()
    qtbot.waitExposed(view)
    grid = view.grid
    img = grid.viewport().grab().toImage()
    rect = grid.device_cell_rect(3, 3)
    dpr = img.devicePixelRatio()
    px = img.pixelColor(int((rect.left() + 4) * dpr), int((rect.top() + 4) * dpr))
    assert (px.red(), px.green(), px.blue()) == (0, 255, 0)


# -- View > Custom Views --------------------------------------------------------------


def test_custom_views_add_show_delete_and_undo() -> None:
    book = Book("One", "Two")
    one = book.sheet("One")
    one.extra["zoom"] = 150
    one.view_state.zoom_scale = 150
    one.view_state.top_left_cell = "C10"
    one.freeze_rows = 2
    book.ok("ledger.view.add_custom", name="Wide")
    assert [v.name for v in cv.custom_views(book.workbook)] == ["Wide"]

    one.extra.pop("zoom")
    one.view_state.zoom_scale = None
    one.view_state.top_left_cell = None
    one.freeze_rows = 0
    book.workbook.set_active_sheet_index(1)
    book.ok("ledger.view.show_custom", name="wide")
    assert book.workbook.active_sheet_index == 0
    assert one.extra["zoom"] == 150 and one.view_state.top_left_cell == "C10"
    assert one.freeze_rows == 2

    book.ok("ledger.view.delete_custom", name="Wide")
    assert cv.custom_views(book.workbook) == []
    book.undo()
    assert [v.name for v in cv.custom_views(book.workbook)] == ["Wide"]
    assert book.error("ledger.view.show_custom", name="Missing")["code"] == "invalid_params"


def test_custom_views_are_refused_in_a_workbook_with_a_table() -> None:
    book = Book()
    book.sheet().tables.append(object())
    assert book.error("ledger.view.add_custom", name="V")["code"] == "invalid_params"


def test_custom_views_round_trip() -> None:
    book = Book("One", "Two")
    one = book.sheet("One")
    one.extra["zoom"] = 85
    one.view_state.zoom_scale = 85
    one.view_state.top_left_cell = "B6"
    one.view_state.active_cell = "D4"
    one.view_state.sqref = "D4:E5"
    one.freeze_rows, one.freeze_cols = 1, 1
    book.ok("ledger.view.add_custom", name="Report")
    buf = io.BytesIO()
    write_xlsx(book.workbook, buf)
    with zipfile.ZipFile(io.BytesIO(buf.getvalue())) as z:
        assert "<customWorkbookViews>" in z.read("xl/workbook.xml").decode("utf-8")
        assert "<customSheetView " in z.read("xl/worksheets/sheet1.xml").decode("utf-8")
    back = read_xlsx(buf.getvalue())
    (view,) = cv.custom_views(back)
    assert view.name == "Report" and view.active_sheet == "One"
    sv = view.sheets["One"]
    assert (sv.zoom, sv.top_left, sv.active_cell, sv.sqref) == (85, "B6", "D4", "D4:E5")
    assert (sv.freeze_rows, sv.freeze_cols) == (1, 1)
    assert "Two" in view.sheets


def test_custom_views_dialog_adds_and_shows(qapp: QApplication, monkeypatch) -> None:
    from PySide6.QtWidgets import QInputDialog

    from atboffice.modules.spreadsheet.dialogs.custom_views_dialog import CustomViewsDialog

    wb = WorkbookModel(sheets=[SheetDataModel("S")])
    added: list[str] = []

    def add(name: str) -> bool:
        added.append(name)
        cv.set_custom_views(wb, [*cv.custom_views(wb), cv.CustomView(name=name)])
        return True

    dlg = CustomViewsDialog(wb)
    dlg.add_requested = add
    assert not dlg.btn_show.isEnabled()
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("Mine", True))
    dlg._add()
    assert added == ["Mine"] and dlg.current_name() == "Mine"
    dlg._show()
    assert dlg.chosen_view == "Mine"


# -- View > Ruler, New Window, Save Workspace ----------------------------------------


def test_ruler_shows_over_pages_in_page_layout_view(qapp: QApplication) -> None:
    win = LedgerWindow()
    try:
        win.resize(1100, 700)
        win.show()
        view = win.spreadsheet_view
        act = win.action_registry.get_action("viewRuler")
        assert not view.page_ruler.isVisibleTo(win) and not act.isEnabled()
        view.set_view_mode("page_layout")
        assert view.page_ruler.isVisibleTo(win) and act.isEnabled() and act.isChecked()
        spans = view.page_ruler.page_spans()
        assert spans and all(p < left < right for p, left, right in spans)
        act.trigger()
        assert not view.page_ruler.isVisibleTo(win) and not act.isChecked()
    finally:
        win.close()


def test_new_window_shows_the_same_workbook(qapp: QApplication) -> None:
    from atboffice.core.window_manager import WindowManager

    first = LedgerWindow()
    WindowManager.get_instance().register_window(first)
    second = None
    try:
        first.current_file_path = Path("/tmp/book.xlsx")
        first.action_registry.get_action("newWindow").trigger()
        second = next(
            w
            for w in WindowManager.get_instance().active_windows
            if w is not first
            and getattr(w, "spreadsheet_view", None) is not None
            and w.spreadsheet_view.workbook is first.spreadsheet_view.workbook
        )
        assert second.spreadsheet_view.grid.history is first.spreadsheet_view.grid.history
        assert first.windowTitle().startswith("book.xlsx:1")
        assert second.windowTitle().startswith("book.xlsx:2")
        first.set_modified(True)
        assert second.is_modified
        # closing one of them does not ask to save; the other keeps the workbook
        assert second.maybe_save_prompt() is True
    finally:
        for w in (second, first):
            if w is not None:
                w._is_modified = False
                w.close()


def test_save_workspace_writes_and_reads_back(qapp: QApplication, tmp_path: Path) -> None:
    from atboffice.ui.shell.ledger_window_ops import read_workspace, write_workspace

    saved = LedgerWindow()
    unsaved = LedgerWindow()
    try:
        saved.current_file_path = tmp_path / "a.xlsx"
        left_out = write_workspace(tmp_path / "set", [saved, unsaved])
        assert left_out == [unsaved]
        (entry,) = read_workspace(tmp_path / "set.atbw")
        assert entry["path"] == str((tmp_path / "a.xlsx").resolve())
        assert len(entry["geometry"]) == 4
        bad = tmp_path / "bad.atbw"
        bad.write_text("{}", encoding="utf-8")
        with pytest.raises(ValueError):
            read_workspace(bad)
    finally:
        saved.close()
        unsaved.close()
