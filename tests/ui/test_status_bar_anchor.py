# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Issue #672: status bar view switcher and zoom control stay anchored to the right."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QRect
from PySide6.QtWidgets import QApplication, QMainWindow, QSizePolicy

from atboffice.core.settings import AppSettings
from atboffice.ui.components.office_status_bar import OfficeStatusBar, StatusBarZoomControl
from atboffice.ui.shell.lectern_window import LecternWindow
from atboffice.ui.shell.ledger_window import LedgerWindow
from atboffice.ui.shell.quire_window import QuireWindow


@pytest.fixture(autouse=True)
def _reset_theme_settings():
    AppSettings.reset_instance()
    yield
    AppSettings.reset_instance()


def _geometries(sb: OfficeStatusBar) -> tuple[QRect, QRect]:
    QApplication.processEvents()
    assert sb.view_group is not None and sb.zoom_control is not None
    return QRect(sb.view_group.geometry()), QRect(sb.zoom_control.geometry())


def _assert_right_anchored(sb: OfficeStatusBar) -> None:
    group, zoom = _geometries(sb)
    assert group.right() < zoom.left()
    # The zoom control is the last field: its right edge meets the bar's
    # right edge, less the layout margin.
    assert sb.width() - zoom.right() <= 12


def _check_stable(sb: OfficeStatusBar) -> None:
    idle = _geometries(sb)
    _assert_right_anchored(sb)

    sb.showMessage("Temporary status tip")
    assert _geometries(sb) == idle
    _assert_right_anchored(sb)

    sb.clearMessage()
    assert _geometries(sb) == idle

    sb.showMessage("")  # an empty status tip is what hovering the footer sends
    assert _geometries(sb) == idle


def test_zoom_control_has_fixed_horizontal_size_policy(qapp: QApplication) -> None:
    ctrl = StatusBarZoomControl()
    assert ctrl.sizePolicy().horizontalPolicy() == QSizePolicy.Policy.Fixed


def test_bare_status_bar_keeps_controls_right(qapp: QApplication) -> None:
    win = QMainWindow()
    sb = OfficeStatusBar(win)
    win.setStatusBar(sb)
    sb.add_field("page", "Page 1", min_width=60)
    sb.add_field("lang", "English", permanent=True)
    sb.add_view_buttons([("a", "print_layout", "A", lambda: None, True)])
    sb.add_zoom_control()
    win.resize(1200, 400)
    win.show()
    try:
        _check_stable(sb)
    finally:
        win.close()


@pytest.mark.parametrize("window_cls", [QuireWindow, LedgerWindow, LecternWindow])
def test_editor_status_bar_controls_stay_right(qapp: QApplication, window_cls: type) -> None:
    win = window_cls()
    win.resize(1200, 800)
    win.show()
    try:
        _check_stable(win.status_bar)
        win.resize(900, 700)
        _check_stable(win.status_bar)
    finally:
        win.close()
