# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Tests for Issue #664: Ledger Home Alignment/Number/Cells groups and classic-only promotions."""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication, QComboBox

from atboffice.core.settings import AppSettings
from atboffice.ui.shell.ledger_window import LedgerWindow


def _collect_spec_cmds(spec) -> set[str]:
    cmds: set[str] = set()

    def walk_items(items) -> None:
        for item in items:
            if isinstance(item, str):
                if item != "|":
                    cmds.add(item)
            else:
                if getattr(item, "cmd", ""):
                    cmds.add(item.cmd)
                if getattr(item, "row", None):
                    walk_items(item.row)

    for tab in spec.tabs:
        for grp in tab.groups:
            walk_items(grp.items)
    for cset in spec.contextual:
        for tab in cset.tabs:
            for grp in tab.groups:
                walk_items(grp.items)
    return cmds


@pytest.fixture(autouse=True)
def _reset_theme_settings():
    AppSettings.reset_instance()
    yield
    AppSettings.reset_instance()


def test_ledger_ribbon_groups_and_promoted_commands(qapp: QApplication) -> None:
    win = LedgerWindow()
    try:
        win.set_theme("blue", style="ribbon")
        rb = win.ribbon_bar
        assert rb is not None

        home_tab = next(t for t in rb.spec.tabs if t.tab_id == "home")
        group_labels = [g.label for g in home_tab.groups]
        assert "单元格" in group_labels

        expected_cmds = {
            "increaseFont",
            "decreaseFont",
            "alignTop",
            "alignMiddle",
            "alignBottom",
            "wrapText",
            "insertCellsMenu",
            "deleteCellsMenu",
            "format_cells",
            "fillDown",
            "theme_selector",
            "setPrintArea",
            "removeDuplicates",
            "rowHide",
            "rowUnhide",
            "chart_legend",
        }
        all_cmds = _collect_spec_cmds(rb.spec)
        missing = expected_cmds - all_cmds
        assert not missing, f"Commands missing from Ledger Ribbon: {sorted(missing)}"

        for cmd in expected_cmds:
            assert not rb.resolve_icon(cmd).isNull(), f"Missing Ribbon icon for {cmd}"

        num_combo = rb.findChild(QComboBox, "Ledger_NumberFormatCombo")
        assert num_combo is not None
    finally:
        win.close()


def test_ledger_font_step_valign_wrap_and_number_format_undoable(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    win = LedgerWindow()
    try:
        win.set_theme("blue", style="ribbon")
        model = win.spreadsheet_view.model
        win.spreadsheet_view.selection.set_active_cell(0, 0)

        # Increase / Decrease font size
        start_pt = float(
            (model.get_cell(0, 0) and model.get_cell(0, 0).font_size) or model.default_font_size
        )
        win.action_registry.trigger_action("increaseFont")
        c0 = model.get_cell(0, 0)
        assert c0 is not None and c0.font_size > start_pt
        first_up = c0.font_size

        win.action_registry.trigger_action("increaseFont")
        second_up = model.get_cell(0, 0).font_size
        assert second_up > first_up

        win.action_registry.trigger_action("decreaseFont")
        assert model.get_cell(0, 0).font_size == first_up

        assert win.undo_service().undo() is True
        assert model.get_cell(0, 0).font_size == second_up

        # Vertical alignment
        win.action_registry.trigger_action("alignTop")
        assert model.get_cell(0, 0).align_v == "top"
        assert win.action_registry.get_action("alignTop").isChecked() is True
        assert win.action_registry.get_action("alignMiddle").isChecked() is False

        win.action_registry.trigger_action("alignMiddle")
        assert model.get_cell(0, 0).align_v == "center"
        assert win.action_registry.get_action("alignMiddle").isChecked() is True

        win.action_registry.trigger_action("alignBottom")
        assert model.get_cell(0, 0).align_v == "bottom"
        assert win.action_registry.get_action("alignBottom").isChecked() is True

        # Wrap text
        win.action_registry.trigger_action("wrapText")
        assert model.get_cell(0, 0).wrap_text is True
        assert win.action_registry.get_action("wrapText").isChecked() is True
        win.action_registry.trigger_action("wrapText")
        assert model.get_cell(0, 0).wrap_text is False

        # Number format combo
        rb = win.ribbon_bar
        assert rb is not None
        num_combo = rb.findChild(QComboBox, "Ledger_NumberFormatCombo")
        assert num_combo is not None
        idx = num_combo.findText("百分比")
        assert idx >= 0
        num_combo.setCurrentIndex(idx)
        qapp.processEvents()
        assert "%" in (model.get_cell(0, 0).format_code or "")

        # deleteCellsMenu calls grid dialog
        called: list[bool] = []
        monkeypatch.setattr(
            win.spreadsheet_view.grid, "delete_cells_dialog", lambda: called.append(True)
        )
        win.action_registry.trigger_action("deleteCellsMenu")
        assert called == [True]

        win.retranslate_ui()
    finally:
        win.close()


def test_ribbon_group_names_follow_excel_in_english(qapp: QApplication) -> None:
    """#741: Excel's groups are "Cells", "Styles" and "Editing"; tabs "Review"."""
    from atboffice.core.i18n import get_i18n_manager, safe_tr
    from atboffice.ui.shell.ledger_ribbon import build_ledger_ribbon_spec

    manager = get_i18n_manager()
    previous = manager.current_locale
    try:
        manager.set_locale("en")
        win = LedgerWindow()
        try:
            spec = build_ledger_ribbon_spec(win)
            home = next(t for t in spec.tabs if t.tab_id == "home")
            names = {g.label: g.display_label() for g in home.groups}
            assert names["单元格"] == "Cells"
            assert names["样式"] == "Styles"
            assert names["编辑"] == "Editing"
        finally:
            win.close()
        assert safe_tr("审阅") == "Review"
        assert safe_tr("格式") == "Format"
        assert safe_tr("条件格式") == "Conditional Formatting"
        assert safe_tr("单元格") == "Cell"  # a lone cell label elsewhere is unchanged
        manager.set_locale("de")
        assert safe_tr("审阅") == "Überarbeiten"
    finally:
        manager.set_locale(previous)


def test_ribbon_font_combo_follows_the_cell_font(qapp: QApplication) -> None:
    """#741: the Ribbon font and size combos show the active cell's font, not item 0."""
    from atboffice.modules.spreadsheet.models.sheet_model import CellData

    win = LedgerWindow()
    try:
        win.set_theme("blue", style="ribbon")
        model = win.spreadsheet_view.model
        model.set_cell(0, 0, CellData(value="x", font_family="Calibri", font_size=11))
        win.spreadsheet_view.selection.set_active_cell(0, 0)
        win._sync_formatting_toolbar_states()
        source = win.toolbars["formatting"].findChild(QComboBox, "Ledger_FontCombo")
        mirrors = getattr(source, "_ribbon_mirrors", [])
        assert mirrors, "no Ribbon font combo mirrors the toolbar one"
        assert all(m.currentText() == "Calibri" for m in mirrors)
    finally:
        win.close()


def test_excel_p0_ribbon_controls_are_wired(qapp: QApplication) -> None:
    """#742: Excel 2010 Ribbon controls Ledger lacked are on the Ribbon with handlers."""
    win = LedgerWindow()
    try:
        win.set_theme("blue", style="ribbon")
        cmds = _collect_spec_cmds(win.ribbon_bar.spec)
        wired = {
            "orientationMenu",
            "cellStylesMenu",
            "insertTable",
            "printTitles",
            "recentFunctions",
            "arrangeAll",
            "viewSideBySide",
            "synchronousScrolling",
            "resetWindowPosition",
            "switchWindows",
        }
        assert wired <= cmds, sorted(wired - cmds)
        for aid in wired:
            assert win.action_registry.get_action(aid) is not None, aid

        model = win.spreadsheet_view.model
        win.spreadsheet_view.selection.set_active_cell(0, 0)
        win.action_registry.get_action("orientRotateUp").trigger()
        assert model.get_cell(0, 0).text_rotation == 90
        win.action_registry.get_action("orientVertical").trigger()
        assert model.get_cell(0, 0).text_rotation == 255
        win.action_registry.get_action("cellStyleBad").trigger()
        cell = model.get_cell(0, 0)
        assert (cell.bg_color, cell.fg_color) == ("#FFC7CE", "#9C0006")
    finally:
        win.close()


def test_recently_used_functions_put_the_last_one_first() -> None:
    from atboffice.ui.shell import ledger_ribbon_commands as rc

    before = rc.recent_functions()
    try:
        rc.note_function_used("vlookup")
        assert rc.recent_functions()[0] == "VLOOKUP"
        assert len(rc.recent_functions()) <= 10
    finally:
        rc._recent_functions[:] = before


def test_side_by_side_tiles_two_windows_and_syncs_scrolling(qapp: QApplication) -> None:
    from atboffice.core.window_manager import WindowManager

    first, second = LedgerWindow(), LedgerWindow()
    try:
        for w in (first, second):
            WindowManager.get_instance().register_window(w)
            w.show()
        first.action_registry.get_action("viewSideBySide").trigger()
        assert first.side_by_side.partner is second
        assert first.geometry().top() != second.geometry().top()  # stacked
        bar_a = first.spreadsheet_view.grid.verticalScrollBar()
        bar_b = second.spreadsheet_view.grid.verticalScrollBar()
        bar_a.setMaximum(1000)
        bar_b.setMaximum(1000)
        bar_a.setValue(250)
        assert bar_b.value() == 250
        first.action_registry.get_action("viewSideBySide").trigger()
        assert first.side_by_side.partner is None
        bar_a.setValue(10)
        assert bar_b.value() == 250
    finally:
        for w in (first, second):
            w.close()


def test_ribbon_tabs_are_tab_items_for_ui_automation(qapp: QApplication) -> None:
    # Office exposes Ribbon tabs as TabItem; Ledger's showed as CheckBox (#750).
    from PySide6.QtGui import QAccessible

    win = LedgerWindow()
    win.set_theme("blue", style="ribbon")
    ribbon = win.ribbon_bar
    ids = set()
    for tab_id, btn in ribbon._tab_buttons.items():
        acc = QAccessible.queryAccessibleInterface(btn)
        assert acc is not None
        assert acc.role() == QAccessible.Role.PageTab
        assert acc.text(QAccessible.Text.Name)
        ids.add(acc.text(QAccessible.Text.Identifier))
        assert bool(acc.state().selected) == (tab_id == ribbon._current_tab_id)
        assert not acc.state().checkable
    assert len(ids) == len(ribbon._tab_buttons)
    win.close()
