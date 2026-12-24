# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The theme Ledger writes, and workbooks that have none (#919)."""

from __future__ import annotations

import io
import zipfile

import pytest

from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.theme_effects import KEY
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.vfs import etree as ET

NO_THEME = "tests/docs/excel/craft/libreoffice__07be269457bb__validity.xlsx"
THEME = "xl/theme/theme1.xml"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
LISTS = {
    "fillStyleLst": "solidFill",
    "lnStyleLst": "ln",
    "effectStyleLst": "effectStyle",
    "bgFillStyleLst": "solidFill",
}


def _parts(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as package:
        return {name: package.read(name) for name in package.namelist()}


def _assert_three_of_each(theme: bytes) -> None:
    scheme = ET.fromstring(theme).find(f".//{A}fmtScheme")
    assert [child.tag for child in scheme] == [f"{A}{name}" for name in LISTS]
    for name, entry in LISTS.items():
        assert [child.tag for child in scheme.find(f"{A}{name}")] == [f"{A}{entry}"] * 3


def _assert_theme_is_wired(parts: dict[str, bytes], present: bool) -> None:
    assert (THEME in parts) is present
    assert (b"/relationships/theme" in parts["xl/_rels/workbook.xml.rels"]) is present
    assert (b"theme+xml" in parts["[Content_Types].xml"]) is present


@pytest.mark.parametrize("effects", [None, "none", "strong"])
def test_new_workbook_theme_has_three_entries_per_list(effects: str | None) -> None:
    workbook = WorkbookModel()
    if effects:
        workbook.extra[KEY] = effects
    parts = _parts(write_xlsx(workbook))
    _assert_theme_is_wired(parts, True)
    _assert_three_of_each(parts[THEME])


@pytest.mark.parametrize("edited", [False, True])
def test_no_theme_is_added_to_a_file_without_one(edited: bool) -> None:
    workbook = read_xlsx(NO_THEME)
    if edited:
        workbook.sheets[0].set_cell_value(30, 0, "x")
    data = write_xlsx(workbook, None, source_opc=NO_THEME)
    _assert_theme_is_wired(_parts(data), False)
    again = read_xlsx(io.BytesIO(data)).sheets[0]
    assert again.data_validations == workbook.sheets[0].data_validations
    assert (again.get_cell(30, 0) is not None) is edited


def test_chosen_effects_give_a_file_without_a_theme_a_valid_one() -> None:
    workbook = read_xlsx(NO_THEME)
    workbook.extra[KEY] = "strong"
    parts = _parts(write_xlsx(workbook, None, source_opc=NO_THEME))
    _assert_theme_is_wired(parts, True)
    _assert_three_of_each(parts[THEME])
    assert parts[THEME].count(b"outerShdw blurRad") == 3
