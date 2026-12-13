# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Issue 604 (L34, L39-L41): data tools and auditing."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from PySide6.QtWidgets import QApplication, QMessageBox

from atboffice.modules.spreadsheet.calc.audit_tracer import AuditArrow
from atboffice.modules.spreadsheet.dialogs import comment_dialog
from atboffice.modules.spreadsheet.models.filter_model import sort_sheet_columns, sort_sheet_range
from atboffice.modules.spreadsheet.models.sheet_model import CellData, SheetDataModel, Table
from atboffice.modules.spreadsheet.models.validation import DataValidation
from atboffice.ui.shell.ledger_window import LedgerWindow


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


def _select(win: LedgerWindow, r1: int, c1: int, r2: int, c2: int) -> None:
    grid = win.spreadsheet_view.grid
    grid.select_at(r1, c1)
    if (r2, c2) != (r1, c1):
        grid.extend_selection_to(r2, c2)
        grid.selection.set_active_cell(r1, c1)


def test_convert_to_range_removes_the_table(win: LedgerWindow) -> None:
    m = win.spreadsheet_view.model
    for r in range(3):
        m.set_cell_value(r, 0, r)
    m.tables = [Table(id=1, name="T1", r1=0, c1=0, r2=2, c2=0, ref="A1:A3")]
    _select(win, 1, 0, 1, 0)
    win.convert_table_to_range()
    assert m.tables == []
    assert m.get_cell_value(2, 0) == 2
    win.spreadsheet_view.grid.undo()
    assert len(m.tables) == 1


def test_autosum_single_cell_opens_the_editor_with_the_proposal(win: LedgerWindow) -> None:
    m = win.spreadsheet_view.model
    for r in range(3):
        m.set_cell_value(r, 1, r + 1)
    _select(win, 3, 1, 3, 1)
    win.auto_sum()
    ctrl = win.spreadsheet_view.editor_controller
    assert ctrl.is_active and ctrl.in_cell_editor.text() == "=SUM(B1:B3)"
    assert m.get_cell(3, 1) is None, "nothing is committed until Enter"
    assert ctrl.commit()
    assert m.get_cell_value(3, 1) == 6
    _select(win, 9, 9, 9, 9)
    win.auto_sum()
    assert ctrl.in_cell_editor.text() == "=SUM()"
    assert ctrl.in_cell_editor.cursorPosition() == len("=SUM(")
    ctrl.cancel()


def test_autosum_selection_totals_each_column(win: LedgerWindow) -> None:
    m = win.spreadsheet_view.model
    for r in range(2):
        for c in range(2):
            m.set_cell_value(r, c, (r + 1) * (c + 1))
    _select(win, 0, 0, 1, 1)
    win.auto_sum()
    assert m.get_cell(2, 0).formula == "SUM(A1:A2)"
    assert m.get_cell_value(2, 0) == 3 and m.get_cell_value(2, 1) == 6
    win.spreadsheet_view.grid.undo()
    assert m.get_cell(2, 0) is None


def test_sort_left_to_right_and_custom_order() -> None:
    sh = SheetDataModel()
    for c, v in enumerate(["label", "b", "c", "a"]):
        sh.set_cell_value(0, c, v)
    for c, v in enumerate(["x", 2, 3, 1]):
        sh.set_cell_value(1, c, v)
    sort_sheet_columns(sh, 0, 0, 1, 3, [(0, False)], has_header=True)
    assert [sh.get_cell_value(1, c) for c in range(4)] == ["x", 1, 2, 3]

    sh2 = SheetDataModel()
    for r, v in enumerate(["Wed", "Mon", "Tue", "Zed"]):
        sh2.set_cell_value(r, 0, v)
    order = ["Mon", "Tue", "Wed"]
    sort_sheet_range(sh2, 0, 0, 3, 0, [(0, False)], has_header=False, custom_order=order)
    assert [sh2.get_cell_value(r, 0) for r in range(4)] == ["Mon", "Tue", "Wed", "Zed"]


def test_sort_dialog_offers_orientation_and_order(win: LedgerWindow) -> None:
    from atboffice.modules.spreadsheet.dialogs.sort_dialog import SortDialog

    m = win.spreadsheet_view.model
    dlg = SortDialog(m, 0, 0, 2, 2)
    dlg.radio_left_right.setChecked(True)
    assert dlg.is_left_to_right()
    assert dlg.combo_primary.count() == 3  # one entry per row
    dlg.combo_order.setCurrentIndex(1)
    assert dlg.custom_order()
    dlg.deleteLater()


def test_circular_reference_warns_and_shows_in_the_status_bar(
    win: LedgerWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    warned: list[str] = []
    monkeypatch.setattr(
        QMessageBox,
        "warning",
        staticmethod(lambda *a, **k: warned.append(a[1]) or QMessageBox.StandardButton.Ok),
    )
    view = win.spreadsheet_view
    ctrl = view.editor_controller
    ctrl.begin_edit(0, 0, initial_text="=B1")
    ctrl.commit()
    ctrl.begin_edit(0, 1, initial_text="=A1")
    ctrl.commit()
    assert warned, "a warning dialog appears"
    assert view.model.get_cell_value(0, 0) == 0, "Excel shows 0, not #CYCLE!"
    assert win.status_bar.lbl_circular.isVisibleTo(win)
    assert "A1" in win.status_bar.lbl_circular.text() or "B1" in win.status_bar.lbl_circular.text()
    ctrl.begin_edit(0, 1, initial_text="5")
    ctrl.commit()
    assert not win.status_bar.lbl_circular.isVisibleTo(win)


def test_circle_invalid_data_is_bounded_and_uses_the_workbook(win: LedgerWindow) -> None:
    view = win.spreadsheet_view
    wb = view.workbook
    lists = wb.add_sheet("Lists")
    lists.set_cell_value(0, 0, "red")
    lists.set_cell_value(1, 0, "blue")
    sheet = wb.sheets[0]
    wb.set_active_sheet_index(0)
    dv = DataValidation(sqref="A:A", ranges=[(0, 0, 1048575, 0)])
    dv.type = "list"
    dv.formula1 = "Lists!$A$1:$A$2"
    sheet.data_validations = [dv]
    sheet.set_cell_value(5, 0, "red")
    sheet.set_cell_value(2, 0, "green")
    sheet.set_cell_value(9, 0, "pink")
    win.circle_invalid()
    assert sheet.invalid_circles == [(2, 0), (9, 0)]


def test_trace_error_ignores_text_and_replaces_arrows(
    win: LedgerWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    info: list[str] = []
    monkeypatch.setattr(
        QMessageBox,
        "information",
        staticmethod(lambda *a, **k: info.append(a[2]) or QMessageBox.StandardButton.Ok),
    )
    m = win.spreadsheet_view.model
    m.set_cell(0, 0, CellData(value="#hashtag"))
    _select(win, 0, 0, 0, 0)
    win.trace_error()
    assert info, "text that starts with # is not an error"
    m.set_cell_value(0, 1, 0)
    m.set_cell(0, 2, CellData(formula="1/B1"))
    win.spreadsheet_view.workbook.recalculate()
    _select(win, 0, 2, 0, 2)
    win.trace_error()
    first = list(m.audit_arrows)
    win.trace_error()
    assert len(m.audit_arrows) == len(first), "arrows do not pile up"
    assert all(isinstance(a, AuditArrow) for a in m.audit_arrows)


def test_comments_use_the_user_name_and_a_real_editor(
    win: LedgerWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = {}

    class FakeCommentDialog:
        def __init__(self, existing_text: str = "", author: str = "", **_kw) -> None:
            seen["author"] = author
            self._text = seen.get("next_text", "note")

        def setWindowTitle(self, _t: str) -> None:  # noqa: N802
            pass

        def exec(self) -> int:
            return 1

        def get_text(self) -> str:
            return self._text

        def get_author(self) -> str:
            return seen["author"]

    monkeypatch.setattr(comment_dialog, "CommentDialog", FakeCommentDialog)
    monkeypatch.setattr(win, "ledger_user_name", lambda: "Ada")
    grid = win.spreadsheet_view.grid
    grid.insert_comment(1, 1)
    cm = grid.model.get_comment(1, 1)
    assert seen["author"] == "Ada" and cm.author == "Ada" and not cm.visible
    seen["next_text"] = "   "
    grid.edit_comment(1, 1)
    assert grid.model.get_comment(1, 1) is None, "an emptied comment is deleted"
