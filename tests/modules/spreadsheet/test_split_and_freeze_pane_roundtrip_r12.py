# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Split and frozen panes of a file survive an edit and a save (#1127)."""

from __future__ import annotations

import re
import zipfile
from io import BytesIO
from pathlib import Path

import pytest

from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.sheet_model import SheetDataModel
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel

CRAFT = Path(__file__).parents[2] / "docs/excel/craft"
SPLIT = CRAFT / "libreoffice__bbb81014f285__split-panes.xlsx"
FROZEN = CRAFT / "libreoffice__9f73617d4e16__freezePaneStartCell.xlsx"


def _panes(data: bytes) -> list[str]:
    with zipfile.ZipFile(BytesIO(data)) as package:
        xml = package.read("xl/worksheets/sheet1.xml").decode()
    return re.findall(r"<(?:pane|selection)\b[^>]*/>", xml)


def _with_view(view: str) -> bytes:
    """A new workbook whose first sheet has the ``view`` markup in its ``<sheetView>``."""
    out = BytesIO()
    with (
        zipfile.ZipFile(BytesIO(write_xlsx(WorkbookModel()))) as source,
        zipfile.ZipFile(out, "w") as target,
    ):
        for name in source.namelist():
            data = source.read(name).decode()
            if name == "xl/worksheets/sheet1.xml":
                views = f'<sheetViews><sheetView workbookViewId="0">{view}</sheetView></sheetViews>'
                data, found = re.subn(r"<sheetViews>.*</sheetViews>", views, data)
                assert found == 1
            target.writestr(name, data)
    return out.getvalue()


def _edited(source: bytes) -> tuple[WorkbookModel, SheetDataModel]:
    workbook = read_xlsx(source)
    sheet = workbook.sheets[0]
    sheet.set_cell_value(0, 25, "edited")  # Z1
    return workbook, sheet


@pytest.mark.parametrize("path", [SPLIT, FROZEN], ids=["split", "frozen"])
def test_an_edit_leaves_the_panes_of_the_file(path: Path) -> None:
    source = path.read_bytes()
    workbook, _ = _edited(source)
    saved = write_xlsx(workbook, None, source)
    assert _panes(saved) == _panes(source)
    assert read_xlsx(saved).sheets[0].get_cell(0, 25).value == "edited"
    # The same without the file at hand, as for a sheet copied to a new workbook.
    assert _panes(write_xlsx(workbook)) == _panes(source)


def test_the_new_selection_belongs_to_the_active_pane() -> None:
    source = FROZEN.read_bytes()
    workbook, sheet = _edited(source)
    sheet.view_state.active_cell, sheet.view_state.sqref = "G12", "G12:H13"
    before, after = _panes(source), _panes(write_xlsx(workbook, None, source))
    assert after[:4] == before[:4]
    assert after[4:] == ['<selection pane="bottomRight" activeCell="G12" sqref="G12:H13"/>']


def test_other_frozen_panes_do_not_take_over_the_ones_of_the_file() -> None:
    source = FROZEN.read_bytes()
    workbook, sheet = _edited(source)
    sheet.freeze_rows, sheet.freeze_cols = 2, 1
    pane = _panes(write_xlsx(workbook, None, source))[0]
    assert pane == (
        '<pane xSplit="1" ySplit="2" topLeftCell="B3" activePane="bottomRight" state="frozen"/>'
    )
    sheet.freeze_rows = sheet.freeze_cols = 0
    assert not any(p.startswith("<pane") for p in _panes(write_xlsx(workbook, None, source)))


@pytest.mark.parametrize(
    "view",
    [
        '<pane xSplit="2400" ySplit="1500.5" topLeftCell="D7" activePane="bottomLeft"/>'
        '<selection activeCell="A1" sqref="A1"/>'
        '<selection pane="bottomLeft" activeCell="A9" activeCellId="1" sqref="C3 A9:B10"/>',
        '<pane ySplit="900" topLeftCell="A4" state="split"/>'
        '<selection activeCell="B2" sqref="B2"/>',
        '<pane ySplit="3" topLeftCell="A20" activePane="bottomLeft" state="frozenSplit"/>'
        '<selection pane="bottomLeft" activeCell="A21" sqref="A21"/>',
        '<pane xSplit="2" activePane="topRight" state="frozen"/>',
    ],
)
def test_panes_are_written_as_read(view: str) -> None:
    source = _with_view(view)
    workbook, _ = _edited(source)
    assert "".join(_panes(write_xlsx(workbook, None, source))) == view


def test_unusable_panes_are_not_written_back() -> None:
    source = _with_view(
        '<pane xSplit="2" topLeftCell="??" activePane="topRight" state="frozen"/>'
        '<selection pane="middle" activeCell="A1" sqref="A1"/>'
    )
    workbook, _ = _edited(source)
    assert _panes(write_xlsx(workbook, None, source))[0] == (
        '<pane xSplit="2" topLeftCell="C1" activePane="topRight" state="frozen"/>'
    )
    source = _with_view('<pane xSplit="nan" activePane="topRight"/>')
    workbook, _ = _edited(source)
    assert _panes(write_xlsx(workbook, None, source)) == []
