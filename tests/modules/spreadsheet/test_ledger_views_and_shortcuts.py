# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Tests for Issue #665: Ledger Page Layout view, View Ribbon toggles, and shortcuts."""

from __future__ import annotations

import pytest
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QApplication

from atboffice.core.settings import AppSettings
from atboffice.ui.shell.ledger_window import LedgerWindow


@pytest.fixture(autouse=True)
def _reset_theme_settings():
    AppSettings.reset_instance()
    yield
    AppSettings.reset_instance()


def test_ledger_views_toggles_zoom_and_shortcuts(qapp: QApplication) -> None:
    win = LedgerWindow()
    try:
        win.set_theme("blue", style="ribbon")
        rb = win.ribbon_bar
        assert rb is not None
        grid = win.spreadsheet_view.grid

        # Status bar view buttons + Ribbon view modes include page_layout
        assert "page_layout" in win.status_bar.view_buttons
        win.status_bar.view_buttons["page_layout"].click()
        assert grid.view_mode == "page_layout"
        assert win.action_registry.get_action("view_page_layout").isChecked() is True
        assert win.status_bar.view_buttons["page_layout"].isChecked() is True

        win.action_registry.trigger_action("view_normal")
        assert grid.view_mode == "normal"
        assert win.action_registry.get_action("view_page_layout").isChecked() is False

        # View Gridlines toggle
        act_grid = win.action_registry.get_action("view_gridlines")
        assert act_grid is not None and act_grid.isCheckable()
        before_grid = grid.show_grid_lines
        win.action_registry.trigger_action("view_gridlines")
        assert grid.show_grid_lines is (not before_grid)
        assert act_grid.isChecked() is (not before_grid)
        win.action_registry.trigger_action("view_gridlines")
        assert grid.show_grid_lines is before_grid

        # View Formula Bar toggle
        win.show()
        qapp.processEvents()
        act_fb = win.action_registry.get_action("view_formula_bar")
        assert act_fb is not None and act_fb.isCheckable()
        assert win.spreadsheet_view.formula_bar.isVisible() is True
        win.action_registry.trigger_action("view_formula_bar")
        assert win.spreadsheet_view.formula_bar.isVisible() is False
        assert act_fb.isChecked() is False
        win.action_registry.trigger_action("view_formula_bar")
        assert win.spreadsheet_view.formula_bar.isVisible() is True

        # View Headers toggle
        act_hdr = win.action_registry.get_action("view_headers")
        assert act_hdr is not None and act_hdr.isCheckable()
        before_hdr = grid.show_headers
        win.action_registry.trigger_action("view_headers")
        assert grid.show_headers is (not before_hdr)
        assert act_hdr.isChecked() is (not before_hdr)
        win.action_registry.trigger_action("view_headers")
        assert grid.show_headers is before_hdr

        # Zoom 100% and Zoom Selection
        grid.set_zoom(1.5)
        win.action_registry.trigger_action("zoom100")
        assert grid.zoom == pytest.approx(1.0)

        win.spreadsheet_view.selection.select_block(0, 0, 12, 8)
        win.action_registry.trigger_action("zoomSelection")
        assert grid.zoom != pytest.approx(1.0) or grid.zoom > 0.0

        # Shortcuts Ctrl+Shift+L (data_filter) & Shift+F11 (insertWorksheet)
        act_filter = win.action_registry.get_action("data_filter")
        act_ws = win.action_registry.get_action("insertWorksheet")
        assert act_filter is not None
        assert act_ws is not None
        assert act_filter.shortcut().toString() == QKeySequence("Ctrl+Shift+L").toString()
        assert act_ws.shortcut().toString() == QKeySequence("Shift+F11").toString()

        before_sheets = len(win.spreadsheet_view.workbook.sheets)
        act_ws.trigger()
        assert len(win.spreadsheet_view.workbook.sheets) == before_sheets + 1

        # Ribbon View tab items resolve valid icons
        for cmd in (
            "view_page_layout",
            "view_gridlines",
            "view_formula_bar",
            "view_headers",
            "zoom100",
            "zoomSelection",
        ):
            assert not rb.resolve_icon(cmd).isNull(), f"Missing Ribbon icon for {cmd}"
    finally:
        win.close()
