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
