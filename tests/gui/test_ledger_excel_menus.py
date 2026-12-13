# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Issue 606 (L19, L20): Excel-shaped menus, border tools and the Chart toolbar."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from PySide6.QtWidgets import QApplication

from atboffice.modules.spreadsheet.dialogs import special_dialogs
from atboffice.modules.spreadsheet.models.sheet_model import CellData
from atboffice.modules.spreadsheet.models.special_cells import fill_series, special_cells
from atboffice.modules.spreadsheet.printing.setup import get_print_setup
from atboffice.modules.spreadsheet.views.object_layer import AnchorType, FloatingObject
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


def _texts(menu) -> list[str]:
    return [a.text() for a in menu.actions() if a.isVisible() and not a.isSeparator()]


def test_format_menu_is_excel_shaped(win: LedgerWindow) -> None:
    reg = win.action_registry
    menus = win.menu_bar.menu_map
    fmt = _texts(menus["format"])
    for word_item in ("format_paragraph", "bullets", "numbering", "format_tabs"):
        act = reg.get_action(word_item)
        assert act is None or not act.isVisible()
    assert (
        any("行" in t for t in fmt)
        and any("列" in t for t in fmt)
        and any("工作表" in t for t in fmt)
    )
    for aid in (
        "fillDown",
        "fillSeries",
        "goTo",
        "goToSpecial",
        "deleteSheet",
        "moveCopySheet",
        "insertRowsMenu",
        "insertColsMenu",
        "insertWorksheet",
        "insertCellsMenu",
        "rowHeight",
        "colWidth",
        "colStandardWidth",
        "sheetHide",
        "setPrintArea",
        "clearPrintArea",
        "draw_group",
        "chart_legend",
        "border_style_dashed",
    ):
        assert reg.has_command(aid), aid


def test_go_to_special_selects_formulas(win: LedgerWindow, monkeypatch: pytest.MonkeyPatch) -> None:
    m = win.spreadsheet_view.model
    m.set_cell(0, 0, CellData(value=1))
    m.set_cell(1, 0, CellData(formula="A1*2"))
    m.set_cell(1, 1, CellData(formula="A1*3"))
    m.set_cell(4, 2, CellData(formula="1"))
    assert special_cells(m, "formulas", (0, 0), None) == [(1, 0, 1, 1), (4, 2, 4, 2)]
    assert special_cells(m, "constants", (0, 0), None) == [(0, 0, 0, 0)]
    monkeypatch.setattr(special_dialogs, "ask_goto_special", lambda parent=None: "formulas")
    win.action_registry.trigger_action("goToSpecial")
    ranges = [(r.min_r, r.min_c, r.max_r, r.max_c) for r in win.spreadsheet_view.selection.ranges]
    assert ranges == [(1, 0, 1, 1), (4, 2, 4, 2)]


def test_fill_series(win: LedgerWindow, monkeypatch: pytest.MonkeyPatch) -> None:
    m = win.spreadsheet_view.model
    m.set_cell_value(0, 0, 2)
    assert fill_series(m, (0, 0, 0, 4), in_rows=True, kind="growth", step=3, stop=100) == 3
    assert [m.get_cell_value(0, c) for c in range(5)] == [2, 6, 18, 54, None]
    m.set_cell_value(0, 6, 1)
    grid = win.spreadsheet_view.grid
    grid.select_at(0, 6)
    grid.extend_selection_to(3, 6)
    monkeypatch.setattr(
        special_dialogs,
        "ask_series",
        lambda in_rows, parent=None: {"in_rows": False, "kind": "linear", "step": 5, "stop": None},
    )
    win.action_registry.trigger_action("fillSeries")
    assert [m.get_cell_value(r, 6) for r in range(4)] == [1, 6, 11, 16]
    grid.undo()
    assert m.get_cell_value(3, 6) is None


def test_print_area_set_and_clear(win: LedgerWindow) -> None:
    grid = win.spreadsheet_view.grid
    grid.select_at(1, 1)
    grid.extend_selection_to(4, 3)
    win.action_registry.trigger_action("setPrintArea")
    assert get_print_setup(win.spreadsheet_view.model).print_area == (1, 1, 4, 3)
    grid.undo()
    assert get_print_setup(win.spreadsheet_view.model).print_area is None
    win.action_registry.trigger_action("setPrintArea")
    win.action_registry.trigger_action("clearPrintArea")
    assert get_print_setup(win.spreadsheet_view.model).print_area is None


def test_insert_worksheet_and_format_row_commands(win: LedgerWindow) -> None:
    wb = win.spreadsheet_view.workbook
    n = len(wb.sheets)
    win.action_registry.trigger_action("insertWorksheet")
    assert len(wb.sheets) == n + 1


def test_draw_and_erase_border_are_real_modes(win: LedgerWindow) -> None:
    grid = win.spreadsheet_view.grid
    m = grid.model
    win.action_registry.trigger_action("border_style_dashed")
    win.action_registry.trigger_action("drawBorder")
    assert grid.border_pen == "draw"
    grid.select_at(1, 1)
    grid.extend_selection_to(2, 2)
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QMouseEvent

    rel = QMouseEvent(
        QMouseEvent.Type.MouseButtonRelease,
        QPointF(5, 5),
        QPointF(5, 5),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    grid.mouseReleaseEvent(rel)
    assert m.get_cell(1, 1).border_top.style == "dashed"
    assert m.get_cell(2, 2).border_right is not None
    win.action_registry.trigger_action("eraseBorder")
    assert grid.border_pen == "erase"
    grid.mouseReleaseEvent(rel)
    assert m.get_cell(1, 1).border_top is None
    win.set_border_pen(None)
    assert grid.border_pen is None


def test_group_selected_shapes(win: LedgerWindow) -> None:
    view = win.spreadsheet_view
    layer = view.object_layer
    a = FloatingObject(id=1, name="A", anchor_type=AnchorType.ABSOLUTE, abs_rect=(10, 10, 50, 40))
    b = FloatingObject(id=2, name="B", anchor_type=AnchorType.ABSOLUTE, abs_rect=(100, 60, 30, 30))
    view.model.drawings = [a, b]
    layer.set_model(view.model)
    layer.select_object(a)
    layer.add_to_selection(b)
    assert win.action_registry.trigger_action("draw_group")
    assert len(view.model.drawings) == 1
    group = view.model.drawings[0]
    assert group.kind == "group" and len(group.children) == 2
    assert group.abs_rect == (10, 10, 120, 80)
    view.grid.undo()
    assert len(view.model.drawings) == 2


def test_chart_toolbar_legend_and_data_table(win: LedgerWindow) -> None:
    view = win.spreadsheet_view
    chart = FloatingObject(id=7, name="Chart 7", kind="chart", chart_data={"legend": "r"})
    view.model.drawings = [chart]
    view.object_layer.set_model(view.model)
    view.object_layer.select_object(chart)
    reg = win.action_registry
    assert reg.get_action("chart_legend").isChecked()
    reg.trigger_action("chart_legend")
    assert chart.chart_data["legend"] == "none"
    reg.trigger_action("chart_data_table")
    assert chart.chart_data["dataTable"] is True
    combo = win.ledger_menus._objects_combo()
    assert combo.count() == 1 and combo.itemText(0) == "Chart 7"
