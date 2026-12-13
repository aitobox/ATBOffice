# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#600 (L25, L26): clipboard text, external priority, tiling, TSV, images, full formats."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

from atboffice.drawing.numfmt import date_to_serial
from atboffice.modules.spreadsheet.models.cell_format import FORMAT_FIELDS
from atboffice.modules.spreadsheet.models.sheet_model import BorderStyle, CellData
from atboffice.modules.spreadsheet.models.tsv import encode_tsv, parse_tsv, tsv_value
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


def _select(grid, r1: int, c1: int, r2: int, c2: int) -> None:
    grid.select_at(r1, c1)
    if (r2, c2) != (r1, c1):
        grid.extend_selection_to(r2, c2)
        grid.selection.set_active_cell(r1, c1)


def test_tsv_round_trip_and_values() -> None:
    rows = [["a", "two\nlines", 'say "hi"'], ["007", "", "x"]]
    assert parse_tsv(encode_tsv(rows)) == rows
    assert parse_tsv("1\t2\n3\t4\n") == [["1", "2"], ["3", "4"]]
    assert tsv_value("007") == ("007", None)
    assert tsv_value("12%") == (pytest.approx(0.12), "0%")
    assert tsv_value("TRUE") == (True, None)
    assert tsv_value("2024/1/2") == (date_to_serial(2024, 1, 2), "yyyy/m/d")
    assert tsv_value("") == (None, None)


def test_copy_puts_displayed_text_on_the_os_clipboard(win: LedgerWindow) -> None:
    grid = win.spreadsheet_view.grid
    grid.model.set_cell(0, 0, CellData(value=date_to_serial(2024, 1, 2), format_code="yyyy/m/d"))
    grid.model.set_cell(0, 1, CellData(value=0.5, format_code="0%"))
    _select(grid, 0, 0, 0, 1)
    grid.copy()
    assert QApplication.clipboard().text() == "2024/1/2\t50%"


def test_newer_external_text_wins_over_the_internal_clipboard(win: LedgerWindow) -> None:
    grid = win.spreadsheet_view.grid
    grid.model.set_cell_value(0, 0, "internal")
    _select(grid, 0, 0, 0, 0)
    grid.copy()
    QApplication.clipboard().setText("external\t007")
    _select(grid, 5, 0, 5, 0)
    grid.paste()
    assert grid.model.get_cell_value(5, 0) == "external"
    assert grid.model.get_cell_value(5, 1) == "007"
    # Without an outside copy the internal clipboard (with formats) still pastes.
    grid.model.set_cell(1, 0, CellData(value=3, bold=True))
    _select(grid, 1, 0, 1, 0)
    grid.copy()
    _select(grid, 6, 0, 6, 0)
    grid.paste()
    assert grid.model.get_cell(6, 0).bold


def test_paste_tiles_over_a_larger_selection(win: LedgerWindow) -> None:
    grid = win.spreadsheet_view.grid
    grid.model.set_cell_value(0, 0, 1)
    grid.model.set_cell_value(0, 1, 2)
    _select(grid, 0, 0, 0, 1)
    grid.copy()
    _select(grid, 3, 0, 4, 3)
    grid.paste()
    got = [[grid.model.get_cell_value(r, c) for c in range(4)] for r in (3, 4)]
    assert got == [[1, 2, 1, 2], [1, 2, 1, 2]]
    grid.undo()
    assert grid.model.get_cell_value(4, 3) is None
    # External text tiles too.
    QApplication.clipboard().setText("x")
    _select(grid, 8, 0, 9, 1)
    grid.paste()
    assert [grid.model.get_cell_value(r, c) for r in (8, 9) for c in (0, 1)] == ["x"] * 4


def test_external_tsv_keeps_quoted_lines_and_types(win: LedgerWindow) -> None:
    grid = win.spreadsheet_view.grid
    QApplication.clipboard().setText('"a\nb"\t12%\tFALSE\r\n007\t2024/1/2\t1,234\r\n')
    _select(grid, 0, 0, 0, 0)
    grid.paste()
    m = grid.model
    assert m.get_cell_value(0, 0) == "a\nb"
    assert m.get_cell_value(0, 1) == pytest.approx(0.12) and m.get_cell(0, 1).format_code == "0%"
    assert m.get_cell_value(0, 2) is False
    assert m.get_cell_value(1, 0) == "007"
    assert m.get_cell(1, 1).format_code == "yyyy/m/d"
    assert m.get_cell_value(1, 2) == 1234
    assert m.get_cell_value(2, 0) is None


def test_image_on_the_clipboard_pastes_as_a_picture(win: LedgerWindow) -> None:
    grid = win.spreadsheet_view.grid
    grid._internal_clipboard = None
    img = QImage(20, 10, QImage.Format.Format_ARGB32)
    img.fill(QColor("red"))
    QApplication.clipboard().setImage(img)
    before = len(grid.model.drawings)
    grid.paste()
    assert len(grid.model.drawings) == before + 1


def _rich_format_cell() -> CellData:
    b = BorderStyle("thin", "#FF0000")
    return CellData(
        value=1,
        bold=True,
        strike=True,
        wrap_text=True,
        indent=2,
        text_rotation=45,
        pattern="gray125",
        pattern_color="#00FF00",
        shrink_to_fit=True,
        locked=False,
        hidden=True,
        border_diag_up=b,
        format_code="0.00",
    )


def _same_format(a: CellData, b: CellData) -> bool:
    return all(getattr(a, f) == getattr(b, f) for f in FORMAT_FIELDS)


def test_paste_special_formats_copies_every_format_attribute(win: LedgerWindow) -> None:
    grid = win.spreadsheet_view.grid
    src = _rich_format_cell()
    grid.model.set_cell(0, 0, src)
    _select(grid, 0, 0, 0, 0)
    grid.copy()
    _select(grid, 2, 2, 2, 2)
    grid.paste_special({"what": "formats"})
    dst = grid.model.get_cell(2, 2)
    assert _same_format(dst, src)
    assert dst.value is None


def test_format_painter_tiles_the_whole_source_block(win: LedgerWindow) -> None:
    grid = win.spreadsheet_view.grid
    grid.model.set_cell(0, 0, _rich_format_cell())
    grid.model.set_cell(0, 1, CellData(value=2, italic=True))
    _select(grid, 0, 0, 0, 1)
    win.toggle_format_painter()
    entries_before = len(grid.history)
    win.apply_format_painter_to_range(5, 0, 6, 3)
    m = grid.model
    assert _same_format(m.get_cell(5, 0), _rich_format_cell())
    assert m.get_cell(6, 2).strike and m.get_cell(6, 3).italic and not m.get_cell(6, 3).bold
    assert len(grid.history) == entries_before + 1, "one undo step, not two"
    grid.undo()
    assert m.get_cell(5, 0) is None or not m.get_cell(5, 0).strike
