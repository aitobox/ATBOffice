# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Home > Cells and Editing name their commands and stay open on wide windows (#1028)."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QToolButton

from atboffice.core.i18n import load_locale
from atboffice.modules.spreadsheet.models.pivot_view import builtin_pivot_style
from atboffice.ui.shell.ledger_window import LedgerWindow
from atboffice.utils import font_registry


@pytest.fixture
def win(qapp: QApplication) -> Iterator[LedgerWindow]:
    w = LedgerWindow()
    w.set_theme("blue", style="ribbon")
    w.show()
    yield w
    load_locale("zh-CN")
    w.set_modified(False)
    w.close()
    w.deleteLater()


def _home(win: LedgerWindow, width: int) -> dict:
    win.resize(width, 860)
    for _ in range(5):
        QApplication.processEvents()
    return {g.group_spec.label: g for g in win.ribbon_bar.groups_for_tab("home")}


def _button(group, command: str) -> QToolButton:
    return next(b for b, _a, item, _i in group._bound_buttons if item.cmd == command)


def test_insert_and_fill_show_their_names(win) -> None:
    groups = _home(win, 1600)
    insert, fill = (
        _button(groups["单元格"], "insertCellsMenu"),
        _button(groups["编辑"], "fillDown"),
    )
    assert insert.text() == "插入"
    assert fill.text() == "填充"
    assert fill.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonTextBesideIcon
    for button in (insert, fill):
        assert button.width() >= button.sizeHint().width()  # nothing is cut off
    load_locale("en")
    win.ribbon_bar.retranslate_ui()
    assert (insert.text(), fill.text()) == ("Insert", "Fill")


def test_the_menu_command_keeps_its_own_name(win) -> None:
    assert win.action_registry.get_action("insertCellsMenu").text().startswith("单元格")


@pytest.mark.parametrize("width", [1920, 2713])
def test_wide_windows_fold_nothing(win, width) -> None:
    assert not any(g.is_folded for g in _home(win, width).values())


def test_groups_close_up_before_one_folds_and_open_again(win) -> None:
    groups = _home(win, 2000)
    full = sum(g.sizeHint().width() for g in groups.values()) + 2 * (len(groups) - 1)
    margin = 2000 - win.ribbon_bar._panel_stack.width()
    _home(win, full + margin - 20)  # 20px short of the usual spacing
    assert not any(g.is_folded for g in groups.values())
    assert sum(g.sizeHint().width() for g in groups.values()) < full
    _home(win, full + margin - 400)
    assert any(g.is_folded for g in groups.values())
    _home(win, 2000)
    assert sum(g.sizeHint().width() for g in groups.values()) + 2 * (len(groups) - 1) == full


@pytest.mark.parametrize("n", range(15, 22))
def test_light_15_to_21_headers_are_bold_as_excel_draws_them(n) -> None:
    """The strokes of Excel's Pivot4.xlsx headers are as thick as its bold subheadings'."""
    spec = builtin_pivot_style(f"PivotStyleLight{n}")
    assert spec is not None
    assert spec.header.bold and spec.total.bold and spec.subheadings[0].bold


def test_a_missing_chinese_face_is_shown_in_simsun(qapp, monkeypatch) -> None:
    monkeypatch.setattr(font_registry, "_WORKSHEET_FAMILIES", {})
    family = font_registry.worksheet_family
    assert family("义启小魏楷") == "宋体"
    # Known faces, faces without serifs and other scripts keep their own fallbacks.
    for name in ("宋体", "微软雅黑", "黑体", "某某圆体", "某某黑体", "Calibri", "Nonesuch", ""):
        assert family(name) == name


def test_an_installed_chinese_face_is_kept(qapp, monkeypatch) -> None:
    monkeypatch.setattr(font_registry, "_WORKSHEET_FAMILIES", {})
    monkeypatch.setattr(
        font_registry.QFontDatabase, "hasFamily", staticmethod(lambda name: name == "某某楷")
    )
    assert font_registry.worksheet_family("某某楷") == "某某楷"
