# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Part names that differ from their relationships in case only (#1151)."""

from __future__ import annotations

import zipfile
from io import BytesIO
from pathlib import Path

import pytest

from atboffice.modules.spreadsheet.io.xlsx_drawing_shapes import drawings_signature
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.vfs.opc import PackageWriter, SourcePackage

CRAFT = Path(__file__).parents[2] / "docs/excel/craft"
CHARTS = CRAFT / "poi__133076db6398__123233_charts.xlsx"
STRINGS = [
    CRAFT / "libreoffice__0ccd960cffd0__tdf131575.xlsx",
    CRAFT / "poi__f04991b0f1da__49609.xlsx",
]


def _names(source: Path | bytes) -> list[str]:
    with zipfile.ZipFile(source if isinstance(source, Path) else BytesIO(source)) as package:
        return [name.replace("\\", "/") for name in package.namelist()]


def _edited(path: Path) -> bytes:
    workbook = read_xlsx(path)
    sheet = workbook.sheets[0]
    sheet.set_cell_value(70, 30, "edited")
    sheet.dirty = workbook.dirty = True
    return write_xlsx(workbook)


def test_the_charts_of_a_sheet_whose_rels_are_in_lower_case_load() -> None:
    drawings = read_xlsx(CHARTS).get_sheet_by_name("Page1_1").drawings
    assert [d.kind for d in drawings] == ["chart"] * 4
    columns = drawings[0].chart_data
    # The file stores no numbers with its charts: they come from the cells.
    assert [s["name"] for s in columns["series"]] == [
        "Camping Equipment",
        "Golf Equipment",
        "Mountaineering Equipment",
        "Outdoor Protection",
        "Personal Accessories",
    ]
    assert all(s["vals"][0] > 1e7 for s in columns["series"])
    assert all(any(any(s["vals"]) for s in d.chart_data["series"]) for d in drawings)


def test_reading_the_numbers_of_a_chart_does_not_change_it() -> None:
    sheet = read_xlsx(CHARTS).get_sheet_by_name("Page1_1")
    assert sheet.extra["xlsx_drawings_signature"] == drawings_signature(sheet.drawings)
    assert "uncached_charts" not in sheet.extra


@pytest.mark.parametrize("path", STRINGS, ids=lambda p: p.stem)
def test_shared_strings_in_another_case_load(path: Path) -> None:
    workbook = read_xlsx(path)
    texts = [c.value for sheet in workbook.sheets for c in sheet.cells.values()]
    texts = [value for value in texts if isinstance(value, str)]
    assert len(texts) > 100
    assert sum(not text for text in texts) < len(texts) / 100


@pytest.mark.parametrize("path", [CHARTS, *STRINGS], ids=lambda p: p.stem)
def test_a_save_keeps_every_part_once_under_its_name(path: Path) -> None:
    before, data = _names(path), _edited(path)
    after = _names(data)
    assert len({name.lower() for name in after}) == len(after)
    standard = {"[content_types].xml": "[Content_Types].xml"}
    assert {standard.get(name, name) for name in before} <= set(after)

    first, again = read_xlsx(path), read_xlsx(data)
    assert again.sheets[0].get_cell(70, 30).value == "edited"
    for old, new in zip(first.sheets, again.sheets, strict=True):
        assert len(new.drawings) == len(old.drawings)
        for key, cell in old.cells.items():
            assert new.cells[key].value == cell.value

    with zipfile.ZipFile(BytesIO(data)) as package:
        assert b"\\" not in package.read("[Content_Types].xml")


def test_changed_drawings_replace_those_of_the_file() -> None:
    workbook = read_xlsx(CHARTS)
    sheet = workbook.get_sheet_by_name("Page1_1")
    del sheet.drawings[0]
    sheet.dirty = workbook.dirty = True
    data = write_xlsx(workbook)
    assert len(read_xlsx(data).get_sheet_by_name("Page1_1").drawings) == 3
    assert [n for n in _names(data) if n.endswith("heet1.xml.rels")] == [
        "xl/worksheets/_rels/sheet1.xml.rels"
    ]


def _package(parts: dict[str, bytes]) -> SourcePackage:
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w") as package:
        for name, data in parts.items():
            package.writestr(name, data)
    return SourcePackage.from_bytes(buffer.getvalue())


def test_a_part_named_exactly_is_preferred() -> None:
    package = _package({"xl/A.xml": b"<A/>", "xl/a.xml": b"<a/>"})
    assert package.read_part("xl/a.xml") == b"<a/>"
    assert package.read_part("xl/A.xml") == b"<A/>"
    assert not package.has_part("xl/b.xml")
    with pytest.raises(KeyError):
        package.read_part("xl/b.xml")


def test_only_a_writer_that_ignores_case_replaces_a_part_in_another_case() -> None:
    package = _package({"xl/A.xml": b"<A/>"})
    strict, loose = PackageWriter(package), PackageWriter(package, ignore_case=True)
    for writer in (strict, loose):
        writer.add_part("xl/a.xml", b"<new/>")
    assert {"xl/A.xml", "xl/a.xml"} <= set(_names(strict.to_bytes()))
    assert "xl/a.xml" not in _names(loose.to_bytes())
    assert loose.read_part("xl/a.xml") == b"<new/>"
    loose.delete_part("xl/a.xml")
    assert "xl/A.xml" not in _names(loose.to_bytes())
