# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#598 (L21-L23): typed input parsing, formula syntax errors, formatted edit text."""

from __future__ import annotations

import datetime
from collections.abc import Iterator

import pytest
from PySide6.QtWidgets import QApplication, QMessageBox

from atboffice.drawing.numfmt import date_to_serial
from atboffice.modules.spreadsheet.models.sheet_model import CellData
from atboffice.modules.spreadsheet.models.typed_input import edit_text, parse_entry
from atboffice.modules.spreadsheet.views.editor_controller import EditorMode
from atboffice.ui.shell.ledger_window import LedgerWindow

TODAY = datetime.date(2026, 12, 12)


@pytest.mark.parametrize(
    ("text", "value", "fmt"),
    [
        ("42", 42, None),
        ("-3.5", -3.5, None),
        ("12%", 0.12, "0%"),
        ("12.5%", 0.125, "0.0%"),
        ("$1,234.50", 1234.5, "$#,##0.00"),
        ("-$5", -5, "$#,##0"),
        ("¥300", 300, '"¥"#,##0'),
        ("1,234", 1234, "#,##0"),
        ("(250)", -250, None),
        ("1.5E+3", 1500.0, "0.00E+00"),
        ("1 1/2", 1.5, "# ?/?"),
        ("2024/1/2", date_to_serial(2024, 1, 2), "yyyy/m/d"),
        ("2024-01-02", date_to_serial(2024, 1, 2), "yyyy-m-d"),
        ("1/2/2024", date_to_serial(2024, 1, 2), "m/d/yyyy"),
        ("3/4", date_to_serial(2026, 3, 4), "d-mmm"),
        ("2-Jan-24", date_to_serial(2024, 1, 2), "d-mmm-yy"),
        ("13:45", (13 * 60 + 45) / 1440, "h:mm"),
        ("1:30 PM", (13 * 60 + 30) / 1440, "h:mm AM/PM"),
        ("TRUE", True, None),
        ("false", False, None),
    ],
)
def test_parse_entry_recognises_excel_inputs(text: str, value: object, fmt: str | None) -> None:
    got, got_fmt = parse_entry(text, TODAY)
    assert got == pytest.approx(value) if isinstance(value, float) else got == value
    assert got_fmt == fmt


@pytest.mark.parametrize("text", ["1_000", "1e999", "'123", "12,34", "2/30/2024", "abc", "1.2.3"])
def test_parse_entry_keeps_text(text: str) -> None:
    got, fmt = parse_entry(text, TODAY)
    assert isinstance(got, str) and fmt is None
    if text.startswith("'"):
        assert got == "123"


def test_parse_entry_date_and_time() -> None:
    got, fmt = parse_entry("2024/1/2 6:00", TODAY)
    assert got == pytest.approx(date_to_serial(2024, 1, 2) + 0.25)
    assert fmt == "yyyy/m/d h:mm"


def test_edit_text_matches_excel() -> None:
    assert edit_text(CellData(value=True)) == "TRUE"
    assert edit_text(CellData(value=0.1 + 0.2)) == "0.3"
    assert edit_text(CellData(value=5.0)) == "5"
    assert edit_text(CellData(value=0.125, format_code="0.0%")) == "12.5%"
    serial = date_to_serial(2024, 1, 2)
    assert edit_text(CellData(value=serial, format_code="yyyy/m/d")) == "2024/1/2"
    assert (
        edit_text(CellData(value=serial + 0.5, format_code="m/d/yyyy h:mm")) == "2024/1/2 12:00:00"
    )
    assert edit_text(CellData(value=0.75, format_code="h:mm")) == "18:00:00"
    assert edit_text(CellData(value="x", quote_prefix=True)) == "'x"
    assert edit_text(CellData(formula="SUM(A1)")) == "=SUM(A1)"
    for text in ("2024/1/2", "12.5%", "TRUE", "18:00:00"):
        v, f = parse_entry(text, TODAY)
        assert edit_text(CellData(value=v, format_code=f or "General")) == text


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


def _enter(win: LedgerWindow, r: int, c: int, text: str) -> bool:
    ctrl = win.spreadsheet_view.editor_controller
    ctrl.begin_edit(r, c, mode=EditorMode.ENTER, initial_text=text)
    return ctrl.commit()


def test_typed_percent_and_currency_set_value_and_format(win: LedgerWindow) -> None:
    grid = win.spreadsheet_view.grid
    assert _enter(win, 0, 0, "12%")
    cell = grid.model.get_cell(0, 0)
    assert cell.value == pytest.approx(0.12) and cell.format_code == "0%"
    assert grid.model.get_formatted_text(0, 0) == "12%"
    assert _enter(win, 1, 0, "1_000")
    assert grid.model.get_cell_value(1, 0) == "1_000"
    # An existing number format is kept when the entry implies another.
    grid.model.ensure_cell(2, 0).format_code = "0.000"
    assert _enter(win, 2, 0, "$5")
    assert grid.model.get_cell(2, 0).format_code == "0.000"
    grid.undo()
    grid.undo()
    grid.undo()
    assert grid.model.get_cell_value(0, 0) is None


def test_malformed_formula_shows_syntax_error_and_keeps_editing(
    win: LedgerWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    shown: list[str] = []
    monkeypatch.setattr(
        QMessageBox,
        "warning",
        staticmethod(lambda *a, **k: shown.append(a[2]) or QMessageBox.StandardButton.Ok),
    )
    ctrl = win.spreadsheet_view.editor_controller
    assert not _enter(win, 0, 0, "=SUM(A1")
    assert shown and ctrl.is_active
    assert win.spreadsheet_view.grid.model.get_cell(0, 0) is None
    ctrl.cancel()


def test_formula_is_evaluated_once(win: LedgerWindow, monkeypatch: pytest.MonkeyPatch) -> None:
    """The editor only checks the syntax; the workbook recalculation evaluates."""
    import atboffice.modules.spreadsheet.views.editor_controller as ec

    calls: list[int] = []
    real = ec.evaluate_ast
    monkeypatch.setattr(ec, "evaluate_ast", lambda *a, **k: calls.append(1) or real(*a, **k))
    grid = win.spreadsheet_view.grid
    grid.model.set_cell_value(0, 0, 2)
    grid._resolve_workbook().recalculate()
    assert _enter(win, 0, 1, "=A1*3")
    assert grid.model.get_cell_value(0, 1) == 6
    assert calls == []
    assert _enter(win, 0, 0, "4")
    assert grid.model.get_cell_value(0, 1) == 12


def test_formula_bar_and_editor_show_edit_text(win: LedgerWindow) -> None:
    view = win.spreadsheet_view
    grid = view.grid
    assert _enter(win, 0, 0, "TRUE")
    assert _enter(win, 1, 0, "2024/1/2")
    grid.select_at(0, 0)
    view.editor_controller._update_formula_bar_from_model()
    assert view.formula_bar.text() == "TRUE"
    grid.select_at(1, 0)
    view.editor_controller._update_formula_bar_from_model()
    assert view.formula_bar.text() == "2024/1/2"
    view.editor_controller.begin_edit(1, 0)
    assert view.editor_controller.in_cell_editor.text() == "2024/1/2"
    view.editor_controller.cancel()
