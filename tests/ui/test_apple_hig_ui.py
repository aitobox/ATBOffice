# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Apple HIG UI beautification, typography, HiDPI icon, and anti-overflow tests."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from PySide6.QtCore import QSize
from PySide6.QtWidgets import QApplication, QToolButton

from atboffice.core.i18n import SUPPORTED_LOCALES, load_locale, safe_tr
from atboffice.core.recent_files import RecentItem
from atboffice.core.settings import AppSettings
from atboffice.ui.components.color_picker import ColorPickerButton
from atboffice.ui.components.toolbar import OfficeToolBar
from atboffice.ui.components.toolbar_buttons import OfficeSplitButton
from atboffice.ui.dialogs.theme_dialog import ThemeDialog
from atboffice.ui.icons import get_office_icon, get_office_pixmap
from atboffice.ui.shell.lectern_window import LecternWindow
from atboffice.ui.shell.ledger_window import LedgerWindow
from atboffice.ui.shell.quire_window import QuireWindow
from atboffice.ui.shell.start_center import RecentItemWidget, StartCenterWindow
from atboffice.ui.styles.luna_2003 import (
    COLOR_THEME_ITEMS,
    active_theme_and_style,
    read_saved_theme_and_style,
    resolve_theme_and_style,
    ui_font_style,
)


@pytest.fixture(autouse=True)
def _isolated_apple_defaults():
    AppSettings.reset_instance()
    settings = AppSettings.get_instance()
    settings.reset_defaults()
    load_locale("zh-CN")
    yield
    settings.reset_defaults()
    load_locale("zh-CN")
    AppSettings.reset_instance()


def test_fresh_defaults_resolve_to_apple_classic() -> None:
    """Fresh default settings resolve to ('apple', 'classic'), 100% scale, and 14pt font."""
    settings = AppSettings.get_instance()
    assert read_saved_theme_and_style(settings) == ("apple", "classic")
    assert resolve_theme_and_style("apple", None) == ("apple", "classic")
    assert active_theme_and_style(None) == ("apple", "classic")
    assert settings.get_value("view/ui_scale") == "100%"
    assert settings.get_value("edit/default_font_size") == 14

    empty_settings = AppSettings("ATBOfficeEmptyTest", "ATBOfficeEmptyTestApp")
    empty_settings._qsettings.clear()
    empty_settings._qsettings.sync()
    try:
        assert read_saved_theme_and_style(empty_settings) == ("apple", "classic")
        assert empty_settings.get_value("view/ui_scale") == "100%"
        assert empty_settings.get_value("edit/default_font_size") == 14
    finally:
        empty_settings._qsettings.clear()
        empty_settings._qsettings.sync()

    body = ui_font_style("body")
    caption = ui_font_style("caption")
    assert body.pointSizeF() >= 10.0
    assert body.pointSizeF() > caption.pointSizeF()


def test_hidpi_vector_pixmap_and_icon_rendering(qapp: QApplication) -> None:
    """HiDPI vector pixmap honors devicePixelRatio while keeping 1x defaults intact."""
    pix_1x = get_office_pixmap("save", 20)
    assert pix_1x.width() == 20 and pix_1x.height() == 20
    assert pix_1x.devicePixelRatio() == 1.0

    pix_2x = get_office_pixmap("save", 20, dpr=2.0)
    assert pix_2x.width() == 40 and pix_2x.height() == 40
    assert pix_2x.devicePixelRatio() == 2.0

    ico = get_office_icon("fontColor", size=20, swatch_color="#0066CC")
    assert not ico.isNull()


@pytest.mark.parametrize("win_cls", [QuireWindow, LedgerWindow, LecternWindow])
@pytest.mark.parametrize("theme_key", ["apple", "olive"])
def test_ribbon_zero_folding_and_zero_clipping_at_default_size(
    qapp: QApplication, win_cls, theme_key: str
) -> None:
    """Default 1360x840 editors show all Ribbon groups unfolded with zero clipped buttons."""
    win = win_cls()
    try:
        # macOS sizes its interface fonts for the Mac's 72 dpi screens. The offscreen
        # platform used in CI reports 96 dpi, which draws that text a third wider than a
        # Mac does, so widen the window by the same factor to measure what a Mac shows.
        screen = win.screen()
        dpi = screen.logicalDotsPerInch() if screen is not None else 72.0
        if sys.platform == "darwin" and dpi > 72.0:
            win.resize(round(win.width() * dpi / 72.0), win.height())
        win.set_theme(theme_key, style="ribbon")
        win.show()
        qapp.processEvents()
        qapp.processEvents()

        rb = win.ribbon_bar
        assert rb is not None
        assert rb.isVisible()

        groups = rb.groups_for_tab(rb.current_tab_id)
        assert len(groups) >= 4
        folded = [g.group_spec.label for g in groups if g.is_folded]
        assert folded == [], f"{win_cls.__name__} ({theme_key}) folded groups: {folded}"

        clipped = []
        for btn in rb.findChildren(QToolButton):
            if btn.isVisible():
                sh = btn.sizeHint()
                if btn.height() < sh.height() - 1 or btn.width() < sh.width() - 1:
                    label = btn.text() or btn.toolTip()
                    clipped.append((label, btn.width(), btn.height(), sh.width(), sh.height()))
        assert clipped == [], f"{win_cls.__name__} ({theme_key}) clipped buttons: {clipped}"
    finally:
        win.set_modified(False)
        win.close()
        qapp.processEvents()


@pytest.mark.parametrize(
    "theme,style",
    [("apple", "classic"), ("blue", "classic"), ("apple", "paper")],
)
def test_classic_and_paper_toolbars_hig_metrics_no_overflow(
    qapp: QApplication, theme: str, style: str
) -> None:
    """Classic and Paper modes keep 20x20 icons, 40x28 split/color buttons, and no overflow."""
    win = QuireWindow()
    try:
        win.set_theme(theme, style=style)
        win.show()
        qapp.processEvents()

        for tb_name in ("standard", "formatting", "drawing"):
            tb = win.toolbars[tb_name]
            assert tb.isVisible()
            assert isinstance(tb, OfficeToolBar)
            assert tb.iconSize() == QSize(20, 20)
            ext = tb.findChild(QToolButton, "qt_toolbar_ext_button")
            assert not (ext and ext.isVisible()), f"{tb_name} overflowed at default width"
            for split_btn in tb.findChildren(OfficeSplitButton):
                sh = split_btn.sizeHint()
                assert sh.height() == 28
                assert sh.width() >= 40
            for cp_btn in tb.findChildren(ColorPickerButton):
                assert cp_btn.sizeHint() == QSize(40, 28)
    finally:
        win.set_modified(False)
        win.close()
        qapp.processEvents()


def test_start_center_and_theme_dialog_apple_hig(qapp: QApplication, tmp_path: Path) -> None:
    """Start Center elides long paths safely and ThemeDialog exposes all 6 themes."""
    win = StartCenterWindow()
    try:
        for theme_key in ("apple", "blue"):
            win.set_theme(theme_key)
            win.show()
            qapp.processEvents()
            assert win.current_theme == theme_key

        long_path = tmp_path / ("nested_dir_" * 6) / "annual_report.docx"
        item = RecentItem(
            path=long_path,
            title="annual_report.docx",
            app="quire",
            last_opened=1_700_000_000.0,
            size_bytes=2048,
        )
        row_widget = RecentItemWidget(item=item, on_remove=lambda _p: None)
        assert str(long_path.parent) in row_widget.lbl_meta.text()
        assert row_widget.btn_remove.width() == 28
        assert row_widget.btn_remove.height() == 28
    finally:
        win.close()
        qapp.processEvents()

    assert COLOR_THEME_ITEMS[0][0] == "apple"
    dlg = ThemeDialog()
    try:
        assert list(dlg.color_cards.keys()) == [
            "apple",
            "blue",
            "silver",
            "olive",
            "classic",
            "paper",
        ]
        assert list(dlg.style_cards.keys()) == ["classic", "paper", "ribbon"]
        assert dlg.selected_theme == "apple"
        assert dlg.selected_style == "classic"
    finally:
        dlg.close()
        qapp.processEvents()


def test_apple_theme_action_and_nine_locales(qapp: QApplication) -> None:
    """Menu exposes theme_apple and all 9 locales translate Apple Modern strings."""
    win = QuireWindow()
    try:
        assert "theme_apple" in win.menu_bar.action_map
        for loc in SUPPORTED_LOCALES:
            load_locale(loc)
            win.retranslate_ui()
            assert safe_tr("Apple 现代") != ""
            assert win.menu_bar.action_map["theme_apple"].text() != ""
    finally:
        win.set_modified(False)
        win.close()
        qapp.processEvents()
