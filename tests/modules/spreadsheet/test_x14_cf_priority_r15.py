# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Conditional formats with a formula that Excel keeps in the x14 extension (#1191)."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
from lxml import etree

from atboffice.modules.spreadsheet.dialogs.conditional_format_dialog import (
    ConditionalFormatDialog,
)
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.conditional_format import (
    CFRule,
    ConditionalFormat,
    RangeStats,
    evaluate_cf_for_cell,
)
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel

FIXTURE = (
    Path(__file__).parents[2]
    / "docs/excel/craft/libreoffice__03ced28f3bd6__conditional_fmt_checkpriority.xlsx"
)
SHEET = "xl/worksheets/sheet1.xml"
NS = {
    "m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    "x14": "http://schemas.microsoft.com/office/spreadsheetml/2009/9/main",
    "xm": "http://schemas.microsoft.com/office/excel/2006/main",
}
GREEN, RED = "#00B050", "#FF0000"


def _fill(book: WorkbookModel, r: int, c: int) -> str | None:
    sheet = book.sheets[0]
    result = evaluate_cf_for_cell(sheet, r, c, RangeStats(sheet, book))
    return result.bg_color if result else None


def _with_x14(rules: str, sqref: str = "A1:A3") -> bytes:
    """The sample with its x14 rules replaced by ``rules``."""
    out = io.BytesIO()
    with zipfile.ZipFile(FIXTURE) as src, zipfile.ZipFile(out, "w") as dst:
        for name in src.namelist():
            data = src.read(name)
            if name == SHEET:
                root = etree.fromstring(data)
                (formats,) = root.iterfind(".//x14:conditionalFormattings", NS)
                formats[:] = etree.fromstring(
                    f'<w xmlns="{NS["m"]}" xmlns:x14="{NS["x14"]}" xmlns:xm="{NS["xm"]}">'
                    f"<x14:conditionalFormatting>{rules}<xm:sqref>{sqref}</xm:sqref>"
                    "</x14:conditionalFormatting></w>"
                )
                data = etree.tostring(root)
            dst.writestr(name, data)
    return out.getvalue()


def _x14_rules(data: bytes) -> list[etree._Element]:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return etree.fromstring(zf.read(SHEET)).findall(".//x14:cfRule", NS)


DXF = (
    '<x14:dxf><font><b/><color rgb="FF0000FF"/></font>'
    '<fill><patternFill><bgColor rgb="FF00B050"/></patternFill></fill></x14:dxf>'
)


def test_priority_is_shared_by_the_main_and_the_x14_rules() -> None:
    book = read_xlsx(FIXTURE)
    assert _fill(book, 0, 0) == GREEN  # x14 rule 3 before main rule 4
    assert _fill(book, 2, 0) == RED  # main rule 1 before x14 rule 2


def test_the_other_sheet_is_read_when_the_cell_is_shown() -> None:
    book = read_xlsx(FIXTURE)
    book.sheets[1].set_cell_value(0, 0, "something else")
    assert _fill(book, 0, 0) == RED


@pytest.mark.parametrize(
    ("rule", "shown"),
    [
        (
            '<x14:cfRule type="expression" priority="1" id="{A}">'
            f"<xm:f>A1=Sheet2!$A$2</xm:f>{DXF}</x14:cfRule>",
            [False, False, True],
        ),
        (
            '<x14:cfRule type="containsText" priority="1" operator="containsText" id="{A}">'
            "<xm:f>NOT(ISERROR(SEARCH(Sheet2!$A$1,A1)))</xm:f><xm:f>Sheet2!$A$1</xm:f>"
            f"{DXF}</x14:cfRule>",
            [True, False, False],
        ),
        (
            '<x14:cfRule type="cellIs" priority="1" operator="notEqual" id="{A}">'
            f"<xm:f>Sheet2!$A$1</xm:f>{DXF}</x14:cfRule>",
            [False, False, True],
        ),
    ],
)
def test_kinds_of_x14_rules(rule: str, shown: list[bool]) -> None:
    book = read_xlsx(_with_x14(rule))
    sheet = book.sheets[0]
    sheet.conditional_formats = [
        cf for cf in sheet.conditional_formats if any(r.x14 for r in cf.rules)
    ]
    results = [evaluate_cf_for_cell(sheet, r, 0, RangeStats(sheet, book)) for r in range(3)]
    assert [result is not None for result in results] == shown
    (hit,) = [result for result in results if result]
    assert (hit.bg_color, hit.fg_color, hit.bold) == (GREEN, "#0000FF", True)


def test_an_edited_sheet_keeps_the_x14_rules_as_they_were() -> None:
    book = read_xlsx(FIXTURE)
    book.sheets[0].set_cell_value(5, 5, 1)
    before, after = _x14_rules(FIXTURE.read_bytes()), _x14_rules(write_xlsx(book))
    assert [etree.tostring(el, method="c14n") for el in after] == [
        etree.tostring(el, method="c14n") for el in before
    ]


def _edit_formats(book: WorkbookModel) -> None:
    """What the Conditional Formatting dialog leaves behind."""
    book.sheets[0].extra["cf_dirty"] = True
    book.sheets[0].dirty = True


def test_edited_formats_write_the_x14_rules_back_to_the_extension() -> None:
    book = read_xlsx(FIXTURE)
    book.sheets[0].add_conditional_format(
        ConditionalFormat(
            sqref="C1",
            ranges=[(0, 2, 0, 2)],
            rules=[CFRule(type="cellIs", operator="equal", formula=["1"], bg_color=RED)],
        )
    )
    _edit_formats(book)
    data = write_xlsx(book)
    rules = _x14_rules(data)
    assert [(r.get("type"), r.get("priority"), r.findtext("xm:f", None, NS)) for r in rules] == [
        ("cellIs", "3", "Sheet2!$A$1"),
        ("cellIs", "2", "Sheet2!$A$2"),
    ]
    # Every element is in a namespace Excel knows.
    ext = rules[0].getparent().getparent().getparent()
    assert ext.tag == f"{{{NS['m']}}}ext"
    assert rules[0].find("x14:dxf/m:fill/m:patternFill", NS) is not None

    again = read_xlsx(data)
    assert (_fill(again, 0, 0), _fill(again, 2, 0)) == (GREEN, RED)


def test_deleted_x14_rules_do_not_come_back() -> None:
    book = read_xlsx(FIXTURE)
    sheet = book.sheets[0]
    sheet.conditional_formats = [cf for cf in sheet.conditional_formats if not cf.rules[0].x14]
    _edit_formats(book)
    data = write_xlsx(book)
    assert _x14_rules(data) == []
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        assert b"extLst" not in zf.read(SHEET)


def test_x14_rules_of_other_kinds_survive_an_edit_of_the_formats() -> None:
    rule = '<x14:cfRule type="cellIs" priority="1" operator="equal" id="{A}"><xm:f>1</xm:f>'
    other = '<x14:cfRule type="aboveAverage" priority="2" id="{B}"><x14:dxf/></x14:cfRule>'
    bar = '<x14:cfRule type="dataBar" priority="3" id="{C}"><x14:dataBar/></x14:cfRule>'
    book = read_xlsx(_with_x14(f"{rule}{DXF}</x14:cfRule>{other}{bar}"))
    _edit_formats(book)
    kinds = [r.get("type") for r in _x14_rules(write_xlsx(book))]
    assert sorted(kinds) == ["aboveAverage", "cellIs", "dataBar"]


def test_the_dialog_leaves_an_x14_rule_in_the_extension(qtbot) -> None:
    book = read_xlsx(FIXTURE)
    cf = next(cf for cf in book.sheets[0].conditional_formats if cf.rules[0].x14)
    dialog = ConditionalFormatDialog(existing_cf=cf, sqref=cf.sqref, ranges=cf.ranges)
    qtbot.addWidget(dialog)
    (rule,) = dialog.get_conditional_format().rules
    assert rule.x14
    assert (rule.formula, rule.bg_color) == (["Sheet2!$A$1"], GREEN)


def test_untouched_x14_rules_keep_what_ledger_does_not_model() -> None:
    look = (
        '<x14:dxf><font><strike/><u/></font><fill><gradientFill degree="90">'
        '<stop position="0"><color rgb="FFFFFFFF"/></stop>'
        '<stop position="1"><color rgb="FF00B050"/></stop></gradientFill></fill></x14:dxf>'
    )
    rule = '<x14:cfRule type="expression" priority="1" id="{A}"><xm:f>Sheet2!$A$1=1</xm:f>'
    data = _with_x14(f"{rule}{look}</x14:cfRule>")
    book = read_xlsx(data)
    _edit_formats(book)
    (before,), (after,) = _x14_rules(data), _x14_rules(write_xlsx(book))
    assert etree.tostring(after, method="c14n", exclusive=True) == etree.tostring(
        before, method="c14n", exclusive=True
    )


def test_an_edited_x14_rule_is_written_as_edited(qtbot) -> None:
    book = read_xlsx(FIXTURE)
    formats = book.sheets[0].conditional_formats
    at = next(i for i, cf in enumerate(formats) if cf.rules[0].x14)
    dialog = ConditionalFormatDialog(
        existing_cf=formats[at], sqref=formats[at].sqref, ranges=formats[at].ranges
    )
    qtbot.addWidget(dialog)
    dialog.rows[0].bg_color = "#123456"
    formats[at] = dialog.get_conditional_format()
    _edit_formats(book)
    again = read_xlsx(write_xlsx(book)).sheets[0].conditional_formats
    assert [cf.rules[0].bg_color for cf in again if cf.rules[0].x14] == ["#123456", GREEN]
