# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Tests for Issue #663: Quire strikethrough, superscript, blank page, zoom, and Alt+Ctrl+M."""

from __future__ import annotations

import pytest
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QApplication

from atboffice.core.settings import AppSettings
from atboffice.ui.shell.quire_window import QuireWindow


@pytest.fixture(autouse=True)
def _reset_theme_settings():
    AppSettings.reset_instance()
    yield
    AppSettings.reset_instance()


def test_quire_strikethrough_and_superscript_undoable(qapp: QApplication) -> None:
    win = QuireWindow()
    try:
        canvas = win.writer_view.canvas_view
        canvas.controller.insert_text("Hello")
        canvas.controller.select_all()

        act_strike = win.action_registry.get_action("strikethrough")
        act_super = win.action_registry.get_action("superscript")
        assert act_strike is not None and act_strike.isCheckable()
        assert act_super is not None and act_super.isCheckable()
        assert act_super.shortcut().toString() == QKeySequence("Ctrl+Shift+=").toString()

        win.action_registry.trigger_action("strikethrough")
        r_pr = win._selection_run_props()
        assert bool(r_pr.strike) is True
        assert act_strike.isChecked() is True

        win.action_registry.trigger_action("superscript")
        r_pr = win._selection_run_props()
        assert r_pr.vert == "superscript"
        assert act_super.isChecked() is True

        # Undo superscript restores previous state
        assert win.undo_service().undo() is True
        r_pr = win._selection_run_props()
        assert r_pr.vert != "superscript"
    finally:
        win.close()


def test_quire_blank_page_gridlines_zoom_and_comment_shortcut(qapp: QApplication) -> None:
    win = QuireWindow()
    try:
        canvas = win.writer_view.canvas_view
        initial_pages = len(canvas.pagination.pages)

        # Insert Blank Page
        assert win.action_registry.has_command("insert_blank_page")
        win.action_registry.trigger_action("insert_blank_page")
        assert len(canvas.pagination.pages) >= initial_pages + 2
        assert win.undo_service().undo() is True
        assert len(canvas.pagination.pages) == initial_pages

        # View Gridlines toggle
        act_grid = win.action_registry.get_action("view_gridlines")
        assert act_grid is not None and act_grid.isCheckable()
        before_grid = bool(getattr(canvas, "show_gridlines", False))
        win.action_registry.trigger_action("view_gridlines")
        assert canvas.show_gridlines is (not before_grid)
        assert act_grid.isChecked() is (not before_grid)

        # Zoom presets
        win.resize(1200, 800)
        canvas.set_zoom(1.5)
        win.action_registry.trigger_action("zoom100")
        assert canvas.zoom == pytest.approx(1.0)

        win.action_registry.trigger_action("zoomPageWidth")
        assert win._zoom_fit == "page_width"

        win.action_registry.trigger_action("zoomOnePage")
        assert win._zoom_fit == "whole_page"

        win.action_registry.trigger_action("zoomTwoPages")
        assert canvas.zoom < 1.0

        # Alt+Ctrl+M bound to insertComment
        act_comment = win.action_registry.get_action("insertComment")
        assert act_comment is not None
        assert act_comment.shortcut().toString() == QKeySequence("Alt+Ctrl+M").toString()

        # All #663 commands appear in Ribbon with icons
        win.set_theme("blue", style="ribbon")
        rb = win.ribbon_bar
        assert rb is not None
        for cmd in (
            "strikethrough",
            "superscript",
            "insert_blank_page",
            "view_gridlines",
            "zoom100",
            "zoomOnePage",
            "zoomTwoPages",
            "zoomPageWidth",
        ):
            assert not rb.resolve_icon(cmd).isNull(), f"Missing Ribbon icon for {cmd}"
    finally:
        win.close()
