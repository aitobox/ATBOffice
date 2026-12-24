# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Tests for Issue #661: Unified status bar zoom slider and view switcher controls."""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication, QDialog

from atboffice.core.settings import AppSettings
from atboffice.modules.writer.views import ViewMode
from atboffice.ui.components.office_status_bar import StatusBarZoomControl
from atboffice.ui.dialogs.zoom_dialog import ZoomDialog
from atboffice.ui.shell.lectern_window import LecternWindow
from atboffice.ui.shell.ledger_window import LedgerWindow
from atboffice.ui.shell.quire_window import QuireWindow


def _choose_zoom(monkeypatch: pytest.MonkeyPatch, percent: int) -> None:
    """Answer the Zoom dialog with ``percent``."""

    def answer(dialog: ZoomDialog) -> int:
        dialog.spin.setValue(percent)
        return int(QDialog.DialogCode.Accepted)

    monkeypatch.setattr(ZoomDialog, "exec", answer)


@pytest.fixture(autouse=True)
def _reset_theme_settings():
    AppSettings.reset_instance()
    yield
    AppSettings.reset_instance()


def test_status_bar_zoom_control_buttons_and_slider(qapp: QApplication) -> None:
    ctrl = StatusBarZoomControl(min_pct=10, max_pct=400, step_pct=10)
    received: list[float] = []
    dialogs: list[bool] = []
    ctrl.zoom_changed.connect(received.append)
    ctrl.zoom_dialog_requested.connect(lambda: dialogs.append(True))

    assert ctrl.zoom() == pytest.approx(1.0)
    assert ctrl.btn_percent.text() == "100%"

    ctrl.btn_zoom_in.click()
    assert received[-1] == pytest.approx(1.1)
    assert ctrl.btn_percent.text() == "110%"

    ctrl.btn_zoom_out.click()
    assert received[-1] == pytest.approx(1.0)
    assert ctrl.btn_percent.text() == "100%"

    # External set_zoom updates display without emitting zoom_changed loop
    before = len(received)
    ctrl.set_zoom(1.5)
    assert len(received) == before
    assert ctrl.zoom() == pytest.approx(1.5)
    assert ctrl.slider.value() == 150
    assert ctrl.btn_percent.text() == "150%"

    # Clamping
    ctrl.set_zoom(9.0)
    assert ctrl.slider.value() == 400
    ctrl.set_zoom(0.01)
    assert ctrl.slider.value() == 10

    ctrl.btn_percent.click()
    assert dialogs == [True]

    ctrl.retranslate_ui()


def test_quire_status_bar_controls(qapp: QApplication, monkeypatch: pytest.MonkeyPatch) -> None:
    win = QuireWindow()
    try:
        sb = win.status_bar
        assert sb.field("words") is not None
        assert sb.field("lang") is not None
        assert sb.zoom_control is not None
        assert {"print", "reading", "web", "outline", "normal"}.issubset(
            set(sb.view_buttons.keys())
        )

        # Clicking view button switches ViewMode and updates checked state
        sb.view_buttons["web"].click()
        assert win.writer_view.view_mode == ViewMode.WEB
        assert sb.view_buttons["web"].isChecked()
        assert not sb.view_buttons["print"].isChecked()

        sb.view_buttons["print"].click()
        assert win.writer_view.view_mode == ViewMode.PRINT
        assert sb.view_buttons["print"].isChecked()

        # Slider -> canvas zoom
        sb.zoom_control.slider.setValue(140)
        assert win.writer_view.canvas_view.zoom == pytest.approx(1.4)
        assert sb.zoom_control.btn_percent.text() == "140%"

        # Canvas zoom -> slider
        win.writer_view.canvas_view.set_zoom(0.8)
        assert sb.zoom_control.slider.value() == 80
        assert sb.zoom_control.btn_percent.text() == "80%"

        # Clicking % opens zoom dialog
        _choose_zoom(monkeypatch, 150)
        sb.zoom_control.btn_percent.click()
        assert win.writer_view.canvas_view.zoom == pytest.approx(1.5)

        win.retranslate_ui()
    finally:
        win.close()


def test_ledger_status_bar_controls(qapp: QApplication, monkeypatch: pytest.MonkeyPatch) -> None:
    win = LedgerWindow()
    try:
        sb = win.status_bar
        assert sb.zoom_control is not None
        assert {"normal", "page_break"}.issubset(set(sb.view_buttons.keys()))

        sb.view_buttons["page_break"].click()
        assert win.spreadsheet_view.grid.view_mode == "page_break"
        assert sb.view_buttons["page_break"].isChecked()
        assert not sb.view_buttons["normal"].isChecked()

        sb.view_buttons["normal"].click()
        assert win.spreadsheet_view.grid.view_mode == "normal"

        # Slider -> grid zoom
        sb.zoom_control.slider.setValue(125)
        assert win.spreadsheet_view.grid.zoom == pytest.approx(1.25)

        # Grid zoom -> slider
        win.spreadsheet_view.grid.set_zoom(0.75)
        assert sb.zoom_control.slider.value() == 75
        assert sb.zoom_control.btn_percent.text() == "75%"

        _choose_zoom(monkeypatch, 200)
        sb.zoom_control.btn_percent.click()
        assert win.spreadsheet_view.grid.zoom == pytest.approx(2.0)

        win.retranslate_ui()
    finally:
        win.close()


def test_lectern_status_bar_controls(qapp: QApplication, monkeypatch: pytest.MonkeyPatch) -> None:
    win = LecternWindow()
    try:
        sb = win.status_bar
        assert sb.zoom_control is not None
        assert win.btn_view_normal is not None
        assert win.btn_view_sorter is not None
        assert win.btn_view_notes is not None
        assert win.btn_view_show is not None

        # Existing view buttons continue working
        win.btn_view_sorter.click()
        assert win.presentation_view.view_mode == "sorter"
        win.btn_view_normal.click()
        assert win.presentation_view.view_mode == "normal"

        # Slider -> presentation canvas zoom
        sb.zoom_control.slider.setValue(120)
        ws = win.presentation_view.workspace
        assert ws.canvas_view.zoom == pytest.approx(1.2)
        assert sb.zoom_control.btn_percent.text() == "120%"

        # Canvas zoom -> slider
        win.set_zoom(0.6)
        assert sb.zoom_control.slider.value() == 60
        assert sb.zoom_control.btn_percent.text() == "60%"

        _choose_zoom(monkeypatch, 150)
        sb.zoom_control.btn_percent.click()
        assert ws.canvas_view.zoom == pytest.approx(1.5)

        win.retranslate_ui()
    finally:
        win.close()


def test_lectern_status_bar_fit_button_fits_the_slide(qapp: QApplication) -> None:
    """Issue #727: PowerPoint's "Fit slide to current window" button right of the %."""
    win = LecternWindow()
    try:
        zc = win.status_bar.zoom_control
        assert zc.btn_fit is not None
        assert zc.btn_fit.objectName() == "statusZoomFit"
        assert zc.btn_fit.toolTip()
        calls: list[str] = []
        win.action_registry.set_handler("zoomFit", lambda: calls.append("fit"))
        zc.btn_fit.click()
        assert calls == ["fit"]
    finally:
        win.close()


def test_word_and_excel_zoom_controls_have_no_fit_button(qapp: QApplication) -> None:
    from atboffice.ui.components.office_status_bar import StatusBarZoomControl

    assert StatusBarZoomControl().btn_fit is None
