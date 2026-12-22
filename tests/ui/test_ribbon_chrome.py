# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Tests for Issue #660: Ribbon shell chrome, CommandSearchBox host, File Exit/Recent, and QAT."""

from __future__ import annotations

import sys

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from atboffice.core.settings import AppSettings
from atboffice.ui.shell.lectern_window import LecternWindow
from atboffice.ui.shell.ledger_window import LedgerWindow
from atboffice.ui.shell.quire_window import QuireWindow


@pytest.fixture(autouse=True)
def _reset_theme_settings():
    AppSettings.reset_instance()
    yield
    AppSettings.reset_instance()


@pytest.mark.parametrize("win_cls", [QuireWindow, LedgerWindow, LecternWindow])
def test_ribbon_mode_hides_classic_menubar_and_hosts_command_search(
    qapp: QApplication, win_cls
) -> None:
    win = win_cls()
    try:
        win.resize(1280, 800)
        win.show()
        qapp.processEvents()

        if sys.platform != "darwin":
            assert win.menu_bar.isVisible() is True

        # Switch to Ribbon mode
        win.set_theme("blue", style="ribbon")
        qapp.processEvents()

        rb = win.ribbon_bar
        assert rb is not None
        if sys.platform != "darwin":
            assert win.menu_bar.isVisible() is False
        assert win.command_search_box is not None
        assert win.command_search_box.parentWidget() is rb._top_bar
        assert win.command_search_box.isVisible() is True

        # QAT includes expanded Office 2010 defaults
        assert {"new", "open", "save", "printPreview", "undo", "redo"}.issubset(
            set(rb.spec.qat[0:2]) | {q if isinstance(q, str) else q.cmd for q in rb.spec.qat}
        )

        # File menu includes recent_files submenu and file_exit
        file_menu = rb.build_file_menu()
        texts = [a.text() for a in file_menu.actions() if not a.isSeparator()]
        assert any(a.menu() is not None for a in file_menu.actions())
        assert len(texts) >= 12
        assert win.action_registry.get_action("file_exit") is not None

        # Switch back to classic restores menu bar and corner search widget
        win.set_theme("blue", style="classic")
        qapp.processEvents()
        if sys.platform != "darwin":
            assert win.menu_bar.isVisible() is True
            assert win.menu_bar.cornerWidget(Qt.Corner.TopRightCorner) is win.command_search_box
    finally:
        win.set_modified(False)
        win.close()
        qapp.processEvents()


@pytest.mark.parametrize("win_cls", [QuireWindow, LedgerWindow, LecternWindow])
def test_ribbon_tabs_read_as_tab_items_with_unique_ids(qapp: QApplication, win_cls) -> None:
    """Word exposes its ribbon tabs as TabItem with distinct AutomationIds, not CheckBox (#765)."""
    from PySide6.QtGui import QAccessible

    win = win_cls()
    try:
        win.resize(1280, 800)
        win.show()
        win.set_theme("blue", style="ribbon")
        qapp.processEvents()
        buttons = list(win.ribbon_bar._tab_buttons.values())
        assert len(buttons) >= 5
        ifaces = [QAccessible.queryAccessibleInterface(b) for b in buttons]
        assert all(i is not None and i.role() == QAccessible.Role.PageTab for i in ifaces)
        ids = [i.text(QAccessible.Text.Identifier) for i in ifaces]
        assert all(ids) and len(set(ids)) == len(ids)
        assert all(i.text(QAccessible.Text.Identifier) != "RibbonTabButton" for i in ifaces)
    finally:
        win.close()
        win.deleteLater()
        qapp.processEvents()
