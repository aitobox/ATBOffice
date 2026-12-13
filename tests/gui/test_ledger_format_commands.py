# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#601 (L27, L28): toolbar state, decimal font sizes, border colour, Clear, CF, Freeze."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from PySide6.QtWidgets import QApplication, QComboBox, QDialog

from atboffice.modules.spreadsheet.models.sheet_model import BorderStyle, CellData, RichTextRun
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


def _select(win: LedgerWindow, r1: int, c1: int, r2: int, c2: int, active=None) -> None:
    grid = win.spreadsheet_view.grid
    grid.select_at(r1, c1)
    if (r2, c2) != (r1, c1):
        grid.extend_selection_to(r2, c2)
    grid.selection.set_active_cell(*(active or (r1, c1)))


def test_decimal_font_size_applies(win: LedgerWindow) -> None:
    _select(win, 0, 0, 0, 0)
    win._apply_font_size("10.5")
    assert win.spreadsheet_view.model.get_cell(0, 0).font_size == 10.5
    win._sync_formatting_toolbar_states()
    combo = win.toolbars["formatting"].findChild(QComboBox, "Ledger_SizeCombo")
    assert combo.currentText() == "10.5"


def test_toggles_read_the_active_cell(win: LedgerWindow) -> None:
    model = win.spreadsheet_view.model
    model.set_cell(0, 0, CellData(value=1, bold=True))
    model.set_cell(2, 0, CellData(value=2, bold=False))
    _select(win, 0, 0, 2, 0, active=(2, 0))
    win._toggle_bold()
    assert all(model.get_cell(r, 0).bold for r in range(3))


def test_combos_refresh_for_default_cells(win: LedgerWindow) -> None:
    model = win.spreadsheet_view.model
    model.set_cell(0, 0, CellData(value=1, font_size=16, font_family="Courier New"))
    combo = win.toolbars["formatting"].findChild(QComboBox, "Ledger_SizeCombo")
    _select(win, 0, 0, 0, 0)
    win._sync_formatting_toolbar_states()
    assert combo.currentText() == "16"
    _select(win, 5, 5, 5, 5)  # an empty cell shows the default size again
    win._sync_formatting_toolbar_states()
    assert combo.currentText() == "10"


def test_border_colour_applies_to_new_borders_only(win: LedgerWindow) -> None:
    model = win.spreadsheet_view.model
    model.set_cell(0, 0, CellData(value=1, border_top=BorderStyle("thin", "#000000")))
    _select(win, 0, 0, 0, 0)
    win.apply_border_color("#FF0000")
    assert model.get_cell(0, 0).border_top.color == "#000000"
    _select(win, 2, 0, 2, 0)
    win.apply_border_preset("bottom")
    assert model.get_cell(2, 0).border_bottom.color == "#FF0000"


def test_clear_all_removes_hyperlinks_and_merges(win: LedgerWindow) -> None:
    model = win.spreadsheet_view.model
    model.set_cell_value(0, 0, "link")
    model.links = [{"ref": "A1", "target": "https://example.com"}, {"ref": "C9", "target": "x"}]
    model.add_merge(0, 0, 0, 1)
    _select(win, 0, 0, 0, 1)
    win.ledger_commands.clear_all()
    assert [lk["ref"] for lk in model.links] == ["C9"]
    assert model.merges == []
    win.spreadsheet_view.grid.undo()
    assert len(model.links) == 2 and model.merges


def test_clear_formats_unmerges_and_keeps_rich_text_as_plain_text(win: LedgerWindow) -> None:
    model = win.spreadsheet_view.model
    model.set_cell(
        0,
        0,
        CellData(
            value=None,
            bold=True,
            rich_runs=[RichTextRun(text="ab", bold=True), RichTextRun(text="cd")],
            spill_origin=(0, 0),
        ),
    )
    model.add_merge(0, 0, 1, 1)
    _select(win, 0, 0, 1, 1)
    win.ledger_commands.clear_formats()
    cell = model.get_cell(0, 0)
    assert cell.value == "abcd" and cell.rich_runs is None and not cell.bold
    assert cell.spill_origin == (0, 0)
    assert model.merges == []


def test_conditional_format_edits_the_overlapping_rule(
    win: LedgerWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    from atboffice.modules.spreadsheet.dialogs import conditional_format_dialog as cfd
    from atboffice.modules.spreadsheet.models.conditional_format import ConditionalFormat

    model = win.spreadsheet_view.model
    model.conditional_formats = [ConditionalFormat(sqref="A1:A10", ranges=[(0, 0, 9, 0)])]
    seen = {}

    class FakeDialog:
        def __init__(self, existing_cf=None, **_kw) -> None:
            seen["existing"] = existing_cf

        def exec(self) -> int:
            return QDialog.DialogCode.Rejected

    monkeypatch.setattr(cfd, "ConditionalFormatDialog", FakeDialog)
    _select(win, 2, 0, 3, 0)
    win.ledger_commands.conditional_format()
    assert seen["existing"] is model.conditional_formats[0]


def test_freeze_panes_at_a1_freezes_the_middle_of_the_window(win: LedgerWindow) -> None:
    grid = win.spreadsheet_view.grid
    _select(win, 0, 0, 0, 0)
    win.ledger_commands.freeze_panes()
    assert grid.freeze_rows > 0 and grid.freeze_cols > 0
    win.ledger_commands.freeze_panes()
    assert (grid.freeze_rows, grid.freeze_cols) == (0, 0)
    _select(win, 3, 2, 3, 2)
    win.ledger_commands.freeze_panes()
    assert (grid.freeze_rows, grid.freeze_cols) == (3, 2)
