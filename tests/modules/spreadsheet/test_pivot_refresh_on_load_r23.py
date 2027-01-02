# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1411: a PivotTable stored without its cells is calculated when the workbook is opened."""

from __future__ import annotations

import io
import re
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from atboffice.core.i18n import safe_tr
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel

CORPUS = Path(__file__).parents[2] / "docs/excel/craft"
EMPTY = CORPUS / "poi__a85fa0e78248__64450.xlsx"
TABLE, CACHE = "xl/pivotTables/pivotTable1.xml", "xl/pivotCache/pivotCacheDefinition1.xml"
SOURCE, TARGET = "xl/worksheets/sheet1.xml", "xl/worksheets/sheet2.xml"
TOTAL = safe_tr("总计")
Edit = Callable[[str], str]


def _sub(name: str) -> str:
    return safe_tr("{0} 汇总").format(name)


def _edited(**edits: Edit) -> io.BytesIO:
    """The workbook with its TABLE, CACHE, SOURCE or TARGET part changed."""
    out = io.BytesIO()
    with zipfile.ZipFile(EMPTY) as old, zipfile.ZipFile(out, "w") as new:
        for name in old.namelist():
            data = old.read(name)
            for key, edit in edits.items():
                if name == globals()[key]:
                    data = edit(data.decode()).encode()
            new.writestr(name, data)
    out.seek(0)
    return out


def _grid(book: WorkbookModel, rows: int, cols: int) -> list[list[Any]]:
    sheet = book.sheets[1]
    return [[sheet.get_cell_value(r, c) for c in range(cols)] for r in range(rows)]


def _shown(book: WorkbookModel) -> bool:
    return any(cell.value is not None for cell in book.sheets[1].cells.values())


def _rows(*rows: tuple[Any, ...]) -> Edit:
    """Put ``rows`` of (uno, dos, siete) below the headers of the source."""

    def cell(ref: str, value: Any) -> str:
        if isinstance(value, str):
            return f'<c r="{ref}" t="inlineStr"><is><t>{value}</t></is></c>'
        return f'<c r="{ref}"><v>{value}</v></c>'

    def edit(xml: str) -> str:
        new = "".join(
            f'<row r="{r}">'
            + "".join(
                cell(f"{col}{r}", value)
                for col, value in zip("ABCDEFGH", (uno, dos, 3, 4, 5, 6, siete, 8), strict=True)
            )
            + "</row>"
            for r, (uno, dos, siete) in enumerate(rows, start=2)
        )
        return re.sub(r'<row r="2">.*?</row>', lambda _m: new, xml)

    return edit


def _area(last: int, items: tuple[Any, ...] = ()) -> Edit:
    """The source ends in row ``last``; ``items`` are those the cache has of uno."""
    shared = "".join(f'<{"s" if isinstance(v, str) else "n"} v="{v}"/>' for v in items)

    def edit(xml: str) -> str:
        return xml.replace("A1:H2", f"A1:H{last}").replace('<n v="1.0"/>', shared or '<n v="1.0"/>')

    return edit


def _by_uno(columns: bool = True, uno: str = 'sortType="ascending"', items: int = 1) -> Edit:
    """A report of siete by uno alone, and by dos across if ``columns``."""

    def edit(xml: str) -> str:
        xml = re.sub(r"<rowFields>.*?</rowFields>", '<rowFields><field x="0"/></rowFields>', xml)
        if not columns:
            xml = re.sub(r"<colFields>.*?</colFields>", "", xml)
        listed = "".join(f'<item x="{i}"/>' for i in range(items)) + '<item t="default"/>'
        return re.sub(
            r'(<pivotField name="uno".*?)sortType="ascending"><items>.*?</items>',
            lambda m: f"{m[1]}{uno}><items>{listed}</items>",
            xml,
            count=1,
        )

    return edit


def test_report_has_the_cells_of_excel() -> None:
    book = read_xlsx(EMPTY)
    assert _grid(book, 8, 7) == [
        ["SUM of siete", None, None, None, "dos", None, None],
        ["uno", "tres", "cinco", "siete", 2, TOTAL, None],
        [1, 3, 5, 7, 7, 7, None],
        [None, None, _sub("5"), None, 7, 7, None],
        [None, _sub("3"), None, None, 7, 7, None],
        [_sub("1"), None, None, None, 7, 7, None],
        [TOTAL, None, None, None, 7, 7, None],
        [None] * 7,
    ]
    assert not book.dirty and not any(sheet.dirty for sheet in book.sheets)


def test_buttons_and_arrows_stand_where_excel_has_them() -> None:
    (view,) = read_xlsx(EMPTY).sheets[1].pivot_views
    assert (view.r1, view.c1, view.r2, view.c2) == (0, 0, 6, 5)
    assert view.buttons == [(2, 0), (2, 1), (2, 2)]
    assert set(view.filter_cells) == {(1, 0), (1, 1), (1, 2), (1, 3), (0, 4)}
    assert view.row_roles[6] == ("grand", 0) and view.row_roles[5] == ("subtotal", 0)


def test_untouched_workbook_is_saved_as_it_was(tmp_path: Path) -> None:
    out = tmp_path / "out.xlsx"
    write_xlsx(read_xlsx(EMPTY), out)
    with zipfile.ZipFile(EMPTY) as before, zipfile.ZipFile(out) as after:
        assert set(before.namelist()) <= set(after.namelist())
        for part in (TABLE, CACHE, SOURCE, TARGET):
            assert after.read(part) == before.read(part), part


def test_edited_workbook_keeps_the_pivot_parts_and_the_report(tmp_path: Path) -> None:
    book = read_xlsx(EMPTY)
    book.sheets[1].set_cell_value(20, 0, "note")
    out = tmp_path / "out.xlsx"
    write_xlsx(book, out)
    with zipfile.ZipFile(EMPTY) as before, zipfile.ZipFile(out) as after:
        for part in (TABLE, CACHE):
            assert after.read(part) == before.read(part), part
    again = read_xlsx(out)
    assert _grid(again, 8, 7) == _grid(book, 8, 7)
    assert again.sheets[1].get_cell_value(20, 0) == "note"


def test_several_items_are_summed_and_grow_the_report() -> None:
    source = _rows(("b", 2, 10), ("a", 2, 1), ("a", 1, 5), ("b", 2, 20))
    book = read_xlsx(_edited(SOURCE=source, CACHE=_area(5), TABLE=_by_uno()))
    assert _grid(book, 6, 5) == [
        ["SUM of siete", "dos", None, None, None],
        ["uno", 1, 2, TOTAL, None],
        ["a", 5, 1, 6, None],
        ["b", None, 30, 30, None],
        [TOTAL, 5, 31, 36, None],
        [None] * 5,
    ]


def test_order_by_hand_descending_and_hidden_items() -> None:
    source = _rows(("a", 2, 1), ("b", 2, 2), ("c", 2, 4))
    cache = _area(4, ("b", "a"))

    def labels(uno: str, items: int = 2, table: Edit = lambda xml: xml) -> list[Any]:
        by_uno = _by_uno(columns=False, uno=uno, items=items)
        file = _edited(SOURCE=source, CACHE=cache, TABLE=lambda xml: table(by_uno(xml)))
        return [row for row in _grid(read_xlsx(file), 6, 2) if row != [None, None]]

    head, total = ["uno", "SUM of siete"], [TOTAL, 7]
    assert labels("") == [head, ["b", 2], ["a", 1], ["c", 4], total]
    assert labels('sortType="descending"') == [head, ["c", 4], ["b", 2], ["a", 1], total]
    hide_b = labels("", table=lambda xml: xml.replace('<item x="0"/>', '<item h="1" x="0"/>', 1))
    assert hide_b == [head, ["a", 1], ["c", 4], [TOTAL, 5]]


def test_totals_that_are_turned_off_and_another_function() -> None:
    def table(xml: str) -> str:
        xml = _by_uno()(xml).replace('fld="6"', 'fld="6" subtotal="max"')
        return xml.replace(' dataCaption=""', ' dataCaption="" rowGrandTotals="0"')

    source = _rows((1, 2, 10), (1, 2, 30))
    book = read_xlsx(_edited(SOURCE=source, CACHE=_area(3), TABLE=table))
    assert _grid(book, 4, 3) == [
        ["SUM of siete", "dos", None],
        ["uno", 2, None],
        [1, 30, None],
        [TOTAL, 30, None],
    ]


def test_report_filter() -> None:
    def table(xml: str) -> str:
        xml = _by_uno(columns=False)(xml).replace('ref="A1:F7"', 'ref="A3:F7" rowPageCount="1"')
        pages = '<pageFields><pageField fld="1" item="0"/></pageFields><dataFields'
        return xml.replace("<dataFields", pages)

    source = _rows((1, 2, 10), (1, 5, 30))
    book = read_xlsx(_edited(SOURCE=source, CACHE=_area(3), TABLE=table))
    assert _grid(book, 5, 2) == [
        ["dos", "2"],
        [None, None],
        ["uno", "SUM of siete"],
        [1, 10],
        [TOTAL, 10],
    ]


@pytest.mark.parametrize(
    "edits",
    [
        {"CACHE": lambda x: x.replace('invalid="1" refreshOnLoad="1"', "")},
        {"CACHE": lambda x: x.replace('type="worksheet"', 'type="external"')},
        {"CACHE": lambda x: x.replace('sheet="Hoja 1"/>', 'sheet="Hoja 1" r:id="rId9"/>')},
        {"CACHE": lambda x: x.replace('sheet="Hoja 1"', 'sheet="Gone"')},
        {"CACHE": _area(1048576)},
        {"CACHE": lambda x: x.replace('name="uno"', 'name="other"')},
        {"TABLE": lambda x: x.replace('outline="0"', 'outline="1"')},
        {"TABLE": lambda x: x.replace('fld="6"', 'fld="6" showDataAs="percentOfTotal"')},
        {"TARGET": lambda x: x.replace('<row r="7"/>', '<row r="7"><c r="F7"><v>1</v></c></row>')},
    ],
    ids="current olap linked no-sheet blank-rows renamed outline percent cells-stored".split(),
)
def test_other_reports_stay_as_stored(
    edits: dict[str, Edit], caplog: pytest.LogCaptureFixture
) -> None:
    sheet = read_xlsx(_edited(**edits)).sheets[1]
    filled = {cell: data.value for cell, data in sheet.cells.items() if data.value is not None}
    assert filled == ({(6, 5): 1} if "TARGET" in edits else {})
    assert "could not be calculated" not in caplog.text


def test_report_does_not_write_over_other_cells() -> None:
    target = '<row r="7"/><row r="8"><c r="A8"><v>1</v></c></row>'
    book = read_xlsx(
        _edited(
            SOURCE=_rows((1, 2, 10), (4, 2, 30)),
            CACHE=_area(3),
            TARGET=lambda x: x.replace('<row r="7"/>', target),
        )
    )
    assert [c.value for c in book.sheets[1].cells.values() if c.value is not None] == [1]


def test_workbooks_with_their_cells_are_not_changed(monkeypatch: pytest.MonkeyPatch) -> None:
    paths = sorted(p for p in CORPUS.glob("*.xlsx") if re.search("pivot", p.name, re.I))
    assert len(paths) >= 3

    def cells(path: Path) -> list[Any]:
        book = read_xlsx(path)
        return [
            ({k: (c.value, c.formula) for k, c in s.cells.items()}, s.pivot_views) for s in book
        ]

    now = [cells(path) for path in paths]
    monkeypatch.setattr(
        "atboffice.modules.spreadsheet.io.xlsx_reader.fill_empty_pivots", lambda _book: None
    )
    assert now == [cells(path) for path in paths]
    assert _shown(read_xlsx(EMPTY)) is False
