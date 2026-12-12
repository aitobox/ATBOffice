# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Format Cells inside borders, clearing fill/borders and merge handling (#593)."""

from __future__ import annotations

from PySide6.QtCore import Qt

from atboffice.modules.spreadsheet.dialogs.format_cells import FormatCellsDialog
from atboffice.modules.spreadsheet.models.selection_model import SelectionModel
from atboffice.modules.spreadsheet.models.sheet_model import (
    BorderStyle,
    CellData,
    SheetDataModel,
)


def _dialog(model, r1, c1, r2, c2):
    sel = SelectionModel()
    sel.select_block(r1, c1, r2, c2)
    target = model.get_cell(r1, c1) or CellData()
    return FormatCellsDialog(target_cell=target, model=model, selection=sel)


def test_inside_borders_apply_between_cells(qapp):
    model = SheetDataModel()
    dlg = _dialog(model, 0, 0, 1, 1)
    dlg.tab_border._preset_outline()
    dlg.tab_border._preset_inside()
    dlg.apply_to_selection()
    a1, b2 = model.get_cell(0, 0), model.get_cell(1, 1)
    assert a1.border_top and a1.border_left and a1.border_right and a1.border_bottom
    assert b2.border_top and b2.border_left and b2.border_right and b2.border_bottom


def test_outline_only_does_not_draw_inside_lines(qapp):
    model = SheetDataModel()
    dlg = _dialog(model, 0, 0, 2, 0)
    dlg.tab_border._preset_outline()
    dlg.apply_to_selection()
    assert model.get_cell(0, 0).border_top is not None
    assert model.get_cell(0, 0).border_bottom is None
    assert model.get_cell(2, 0).border_bottom is not None


def test_none_preset_clears_every_selected_border(qapp):
    model = SheetDataModel()
    thin = BorderStyle("thin")
    model.set_cell(0, 0, CellData(value=1))
    model.set_cell(1, 0, CellData(value=2, border_top=thin, border_left=thin))
    dlg = _dialog(model, 0, 0, 1, 0)
    dlg.tab_border._preset_none()
    dlg.apply_to_selection()
    assert model.get_cell(1, 0).border_top is None
    assert model.get_cell(1, 0).border_left is None


def test_no_color_clears_fill(qapp):
    model = SheetDataModel()
    model.set_cell(0, 0, CellData(value=1, bg_color="#FF0000", pattern="solid"))
    model.set_cell(1, 0, CellData(value=2, bg_color="#00FF00"))
    dlg = _dialog(model, 0, 0, 1, 0)
    dlg.tab_patterns._on_no_color_clicked()
    dlg.apply_to_selection()
    assert model.get_cell(0, 0).bg_color is None
    assert model.get_cell(0, 0).pattern is None
    assert model.get_cell(1, 0).bg_color is None


def test_changing_only_the_font_keeps_other_cells_formats_and_merges(qapp):
    model = SheetDataModel()
    model.set_cell(0, 0, CellData(value="a"))
    model.set_cell(0, 1, CellData(value="b", italic=True, bg_color="#00FF00"))
    model.add_merge(2, 0, 2, 1)
    dlg = _dialog(model, 0, 0, 2, 1)
    assert dlg.tab_alignment.check_merge.checkState() == Qt.CheckState.PartiallyChecked
    dlg.tab_font.check_strike.setChecked(True)
    dlg.apply_to_selection()
    b1 = model.get_cell(0, 1)
    assert b1.strike and b1.italic and b1.bg_color == "#00FF00"
    assert model.merges == [(2, 0, 2, 1)]


def test_merge_checkbox_reflects_an_exact_merge_and_unchecking_unmerges(qapp):
    model = SheetDataModel()
    model.add_merge(0, 0, 1, 1)
    dlg = _dialog(model, 0, 0, 1, 1)
    assert dlg.tab_alignment.check_merge.isChecked()
    dlg.tab_alignment.check_merge.setChecked(False)
    dlg.apply_to_selection()
    assert model.merges == []


def test_unmerged_selection_then_checking_merges(qapp):
    model = SheetDataModel()
    dlg = _dialog(model, 0, 0, 0, 2)
    assert dlg.tab_alignment.check_merge.checkState() == Qt.CheckState.Unchecked
    dlg.tab_alignment.check_merge.setChecked(True)
    dlg.apply_to_selection()
    assert model.merges == [(0, 0, 0, 2)]
