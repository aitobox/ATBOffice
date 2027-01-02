# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Workbooks of older formats become .xlsx files that other applications accept."""

from __future__ import annotations

import io
import math
import re
import zipfile
from pathlib import Path

import pytest

from atboffice.control.runtime import _original_source
from atboffice.modules.spreadsheet.io.xls_reader import _map_vert_align, _number, read_xls
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.io.xmlss_io import _PATTERNS, read_xmlss_workbook, write_xmlss
from atboffice.modules.spreadsheet.models.sheet_model import CellData
from atboffice.modules.spreadsheet.models.validation import DataValidation
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.vfs.opc import is_package_file
from tests._legacy_fixtures import build_biff8_xls

# ECMA-376, 18.18.88 ST_VerticalAlignment and 18.18.55 ST_PatternType
VERTICAL = {"top", "center", "bottom", "justify", "distributed"}
PATTERN_TYPES = {
    *("none", "solid", "mediumGray", "darkGray", "lightGray", "gray125", "gray0625"),
    *(
        f"{shade}{kind}"
        for shade in ("dark", "light")
        for kind in ("Horizontal", "Vertical", "Down", "Up", "Grid", "Trellis")
    ),
}


def _parts(data: bytes) -> dict[str, str]:
    with zipfile.ZipFile(io.BytesIO(data)) as package:
        return {n: package.read(n).decode() for n in package.namelist() if n.endswith(".xml")}


def _sheet_xml(workbook: WorkbookModel) -> str:
    return _parts(write_xlsx(workbook, None))["xl/worksheets/sheet1.xml"]


# --- vertical alignment ------------------------------------------------------------------


def test_every_xls_vertical_alignment_exists_in_xlsx() -> None:
    assert [_map_vert_align(i) for i in range(5)] == [
        "top", "center", "bottom", "justify", "distributed",
    ]  # fmt: skip


def test_centred_cells_are_shown_and_saved_centred() -> None:
    workbook = WorkbookModel()
    cell = CellData(value="a", align_v=_map_vert_align(1))
    workbook.sheets[0].set_cell(0, 0, cell)
    assert cell.get_effective_align_v() == "center"
    styles = _parts(write_xlsx(workbook, None))["xl/styles.xml"]
    assert set(re.findall(r'vertical="(\w+)"', styles)) == {"center"} <= VERTICAL


# --- a package inside a binary workbook ------------------------------------------------------


@pytest.fixture
def xls_with_a_package_inside(tmp_path: Path) -> Path:
    """An .xls whose last bytes are an embedded .docx, as Excel stores an inserted document."""
    inner = io.BytesIO()
    with zipfile.ZipFile(inner, "w") as package:
        package.writestr("word/document.xml", "<w/>")
    path = tmp_path / "embedded.xls"
    path.write_bytes(build_biff8_xls([("Sheet1", {(0, 0): "hello"}, [])]) + inner.getvalue())
    assert zipfile.is_zipfile(path)  # what made these files impossible to save
    return path


def test_only_a_real_package_is_one(xls_with_a_package_inside: Path, tmp_path: Path) -> None:
    assert not is_package_file(xls_with_a_package_inside)
    assert not is_package_file(tmp_path / "missing.xlsx")
    write_xlsx(WorkbookModel(), tmp_path / "real.xlsx")
    assert is_package_file(tmp_path / "real.xlsx")


def test_the_binary_file_is_not_carried_over(xls_with_a_package_inside: Path) -> None:
    class Session:
        path = xls_with_a_package_inside
        never_saved = False

    assert _original_source(Session(), None) is None  # type: ignore[arg-type]


def test_embedded_editor_saves_it_as_xlsx(
    qtbot, xls_with_a_package_inside: Path, tmp_path: Path
) -> None:
    from atboffice import embed

    config = embed.EmbedConfig(mode=embed.EmbedMode.BASIC_EDIT)
    widget = embed.create_embed_widget(xls_with_a_package_inside, config=config)
    qtbot.addWidget(widget)
    widget.load_file(xls_with_a_package_inside)
    widget.save(tmp_path / "copy.xlsx")
    widget.cleanup()
    assert read_xlsx(tmp_path / "copy.xlsx").sheets[0].get_cell(0, 0).value == "hello"


def test_a_document_whose_file_is_gone_can_still_be_saved(qtbot, tmp_path: Path) -> None:
    from atboffice import embed

    path = tmp_path / "a.xlsx"
    write_xlsx(WorkbookModel(), path)
    config = embed.EmbedConfig(mode=embed.EmbedMode.BASIC_EDIT)
    widget = embed.create_embed_widget(path, config=config)
    qtbot.addWidget(widget)
    widget.load_file(path)
    path.unlink()
    widget.save()
    widget.cleanup()
    assert is_package_file(path)


# --- validation that allows any value -----------------------------------------------


def test_a_prompt_without_a_restriction_has_a_valid_type() -> None:
    workbook = WorkbookModel()
    workbook.sheets[0].data_validations = [
        DataValidation(
            type="any", show_input_message=True, input_message="Hint", sqref="A1",
            ranges=[(0, 0, 0, 0)],
        ),
        DataValidation(type="whole", formula1="1", sqref="B1", ranges=[(0, 1, 0, 1)]),
    ]  # fmt: skip
    data = write_xlsx(workbook, None)
    prompt, whole = re.findall(r"<dataValidation [^>]*>", _parts(data)["xl/worksheets/sheet1.xml"])
    assert "type=" not in prompt and 'prompt="Hint"' in prompt
    assert 'type="whole"' in whole
    again = read_xlsx(data).sheets[0].data_validations
    assert [dv.type for dv in again] == ["any", "whole"]


def test_the_format_s_own_name_for_any_value_is_understood() -> None:
    workbook = WorkbookModel()
    workbook.sheets[0].data_validations = [
        DataValidation(type="none", sqref="A1", ranges=[(0, 0, 0, 0)])
    ]
    data = write_xlsx(workbook, None)
    assert 'type="none"' in _parts(data)["xl/worksheets/sheet1.xml"]
    assert read_xlsx(data).sheets[0].data_validations[0].type == "any"


# --- values that are not numbers ----------------------------------------------------


@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf])
def test_what_is_not_a_number_becomes_an_error(value: float) -> None:
    assert _number(value) == "#NUM!"
    workbook = WorkbookModel()
    workbook.sheets[0].set_cell(0, 0, CellData(value=value))
    workbook.sheets[0].set_cell(1, 0, CellData(value=value, formula="=1+1"))
    xml = _sheet_xml(workbook)
    assert xml.count("<v>#NUM!</v>") == 2 and xml.count('t="e"') == 2
    assert "nan" not in xml and "inf" not in xml


def test_numbers_stay_numbers() -> None:
    assert [_number(2.0), _number(2.5)] == [2, 2.5]
    workbook = read_xls(build_biff8_xls([("Sheet1", {(0, 0): 2.5}, [])]))
    assert "<v>2.5</v>" in _sheet_xml(workbook)


# --- fill patterns of XML spreadsheets ----------------------------------------------


def test_patterns_have_the_names_of_the_target_format() -> None:
    assert {name for name in _PATTERNS.values() if name} == PATTERN_TYPES - {"none"}


@pytest.mark.parametrize("own", [name for name in _PATTERNS if name != "None"])
def test_patterns_survive_both_formats(own: str) -> None:
    workbook = WorkbookModel()
    workbook.sheets[0].set_cell(
        0, 0, CellData(value="a", bg_color="#ff0000", pattern=_PATTERNS[own])
    )
    styles = _parts(write_xlsx(workbook, None))["xl/styles.xml"]
    assert f'patternType="{_PATTERNS[own]}"' in styles
    xml = write_xmlss(workbook)
    assert f'ss:Pattern="{own}"' in xml
    assert read_xmlss_workbook(xml).sheets[0].get_cell(0, 0).pattern == _PATTERNS[own]
