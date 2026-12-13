# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Issue 608 (L42, L43): Ledger polish and missing zh-CN translations."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication, QMessageBox

from atboffice.modules.spreadsheet.models.sheet_model import CellData
from atboffice.ui.shell.ledger_formatting import locale_currency_format
from atboffice.ui.shell.ledger_window import LedgerWindow

LOCALE_DIR = Path(__file__).resolve().parents[2] / "src/atboffice/resources/locale"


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


def test_currency_style_follows_the_ui_language(win: LedgerWindow) -> None:
    assert locale_currency_format("zh-CN") == '"¥"#,##0.00'
    assert locale_currency_format("en") == "$#,##0.00"
    assert locale_currency_format("de").endswith('"€"')
    win.spreadsheet_view.grid.select_at(0, 0)
    win.action_registry.trigger_action("currencyStyle")
    assert win.spreadsheet_view.model.get_cell(0, 0).format_code == '"¥"#,##0.00'


def test_merge_and_center_warns_before_discarding_data(
    win: LedgerWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    m = win.spreadsheet_view.model
    m.set_cell(0, 0, CellData(value="keep"))
    m.set_cell(0, 1, CellData(value="lost"))
    grid = win.spreadsheet_view.grid
    grid.select_at(0, 0)
    grid.extend_selection_to(0, 1)
    answers = [QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Ok]
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *a, **k: answers.pop(0)))
    win.toggle_merge_and_center()
    assert m.merges == [] and m.get_cell_value(0, 1) == "lost"
    win.toggle_merge_and_center()
    assert m.merges == [(0, 0, 0, 1)] and m.get_cell_value(0, 1) is None
    grid.undo()
    assert m.get_cell_value(0, 1) == "lost"


def test_name_box_returns_to_the_cell_reference(win: LedgerWindow) -> None:
    view = win.spreadsheet_view
    grid = view.grid
    grid.select_at(1, 1)
    grid.extend_selection_to(3, 2)
    view.editor_controller._update_name_box()
    from atboffice.modules.spreadsheet.calc.references import cell_name

    # Not "3R x 2C": the active cell's reference once the drag is over.
    assert view.formula_bar.name_box.text() == cell_name(*grid.selection.active_cell)


def test_spelling_message_matches_its_scope(
    win: LedgerWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    shown: list[str] = []
    monkeypatch.setattr(
        QMessageBox,
        "information",
        staticmethod(lambda *a, **k: shown.append(a[2]) or QMessageBox.StandardButton.Ok),
    )
    grid = win.spreadsheet_view.grid
    grid.select_at(0, 0)
    grid.extend_selection_to(2, 2)
    win.ledger_commands.check_spelling()
    assert shown and "选定区域" in shown[-1]
    grid.select_at(0, 0)
    win.ledger_commands.check_spelling()
    assert "整个工作表" in shown[-1]


@pytest.mark.parametrize(
    "key",
    [
        "Allow:",
        "Ignore blank",
        "Add >>",
        "Treat consecutive delimiters as one",
        "Text to &display:",
        "&Header row",
        "Colors and &Lines",
        "3 Traffic Lights",
    ],
)
def test_ledger_dialog_strings_have_zh_cn_entries(key: str) -> None:
    zh = json.loads((LOCALE_DIR / "zh-CN.json").read_text(encoding="utf-8"))
    assert zh.get(key) and zh[key] != key
