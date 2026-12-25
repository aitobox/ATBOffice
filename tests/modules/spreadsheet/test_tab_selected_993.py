# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""A save leaves one tab selected once another sheet is active (#993)."""

from __future__ import annotations

import io
import re
import zipfile

import pytest

from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import _with_tab_selected, write_xlsx
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel


def _book(*selected: int, active: int = 0, sheets: int = 3) -> bytes:
    """A file of ``sheets`` sheets whose tabs ``selected`` are selected."""
    wb = WorkbookModel()
    while len(wb.sheets) < sheets:
        wb.add_sheet(name=f"Extra{len(wb.sheets)}")
    for sheet in wb.sheets:
        sheet.set_cell_value(0, 0, sheet.name)
    wb.set_active_sheet_index(active)
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(write_xlsx(wb))) as src, zipfile.ZipFile(out, "w") as dst:
        for name in src.namelist():
            data = src.read(name)
            if m := re.fullmatch(r"xl/worksheets/sheet(\d+)\.xml", name):
                data = _with_tab_selected(data, int(m.group(1)) - 1 in selected)
            dst.writestr(name, data)
    return out.getvalue()


def _parts(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return {n: z.read(n) for n in z.namelist() if n.startswith("xl/worksheets/sheet")}


def _selected(data: bytes) -> list[int]:
    parts = _parts(data)
    return [i for i, n in enumerate(sorted(parts)) if b'tabSelected="1"' in parts[n]]


def _edit(wb: WorkbookModel, index: int) -> None:
    wb.sheets[index].set_cell_value(5, 0, "edited")
    wb.sheets[index].dirty = True
    wb.dirty = True


def test_editing_another_sheet_moves_the_selected_tab() -> None:
    wb = read_xlsx(_book(0))
    wb.set_active_sheet_index(1)
    _edit(wb, 1)
    assert _selected(write_xlsx(wb)) == [1]


def test_moving_to_an_untouched_sheet_moves_the_selected_tab() -> None:
    wb = read_xlsx(_book(0))
    _edit(wb, 0)
    wb.set_active_sheet_index(2)
    assert _selected(write_xlsx(wb)) == [2]


def test_a_new_active_sheet_is_the_only_selected_one() -> None:
    wb = read_xlsx(_book(0))
    wb.add_sheet(name="New")
    wb.set_active_sheet_index(3)
    _edit(wb, 3)
    assert _selected(write_xlsx(wb)) == [3]


def test_a_group_of_the_file_ends_when_another_tab_is_active() -> None:
    wb = read_xlsx(_book(0, 1))
    wb.set_active_sheet_index(2)
    _edit(wb, 2)
    assert _selected(write_xlsx(wb)) == [2]


@pytest.mark.parametrize("selected", [(), (0,), (0, 1)])
def test_an_unedited_save_keeps_every_part(selected: tuple[int, ...]) -> None:
    data = _book(*selected)
    assert _parts(write_xlsx(read_xlsx(data))) == _parts(data)


def test_a_group_of_the_file_stands_while_its_tab_is_active() -> None:
    wb = read_xlsx(_book(0, 1))
    _edit(wb, 0)
    assert _selected(write_xlsx(wb)) == [0, 1]


def test_only_the_first_window_and_the_view_tag_change() -> None:
    part = (
        b'<x:worksheet><x:sheetViews><x:sheetView tabSelected="1" workbookViewId="1"/>'
        b"<x:sheetView showGridLines='0' tabSelected='true' workbookViewId='0'/>"
        b"</x:sheetViews><x:sheetData/></x:worksheet>"
    )
    cleared = part.replace(b" tabSelected='true'", b"")
    assert _with_tab_selected(part, False) == cleared
    assert _with_tab_selected(part, True) == part
    assert _with_tab_selected(cleared, True) == cleared.replace(
        b"<x:sheetView showGrid", b'<x:sheetView tabSelected="1" showGrid'
    )
    assert _with_tab_selected(b"<worksheet><sheetData/></worksheet>", True) == (
        b"<worksheet><sheetData/></worksheet>"
    )
