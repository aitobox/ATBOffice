# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1232: data bars of ranges with negative numbers start at a zero axis, as in Excel 2010."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest
from PySide6.QtGui import QColor, QImage

from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.conditional_format import (
    CFVO,
    CFRule,
    ConditionalFormat,
    DataBarRule,
    evaluate_cf_for_cell,
)
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.modules.spreadsheet.view import SpreadsheetView

CRAFT = Path(__file__).parents[3] / "docs/excel/craft"
NEW_STYLE = CRAFT / "poi__48c9cc6ad6e4__NewStyleConditionalFormattings.xlsx"
THEME = CRAFT / "libreoffice__bd1fd639394a__cond_format_theme_color2.xlsx"


def _book(values: list[float], bar: DataBarRule) -> WorkbookModel:
    book = WorkbookModel()
    sheet = book.sheets[0]
    for r, value in enumerate(values):
        sheet.set_cell_value(r, 0, value)
    rule = CFRule(type="dataBar", data_bar=bar)
    ranges = [(0, 0, len(values) - 1, 0)]
    sheet.add_conditional_format(ConditionalFormat(ranges=ranges, rules=[rule]))
    return book


def _bars(values: list[float], bar: DataBarRule) -> list[dict]:
    sheet = _book(values, bar).sheets[0]
    return [evaluate_cf_for_cell(sheet, r, 0).data_bar for r in range(len(values))]


def _automatic(**options) -> DataBarRule:
    ends = [CFVO("autoMin"), CFVO("autoMax")]
    return DataBarRule(cfvos=ends, min_len=0.0, max_len=1.0, **options)


def _cell_image(qtbot, book: WorkbookModel, row: int, col: int) -> QImage:
    view = SpreadsheetView(workbook=book)
    qtbot.addWidget(view)
    view.resize(1400, 900)
    view.show()
    qtbot.waitExposed(view)
    grid = view.grid
    grid.selection.select_cell(30, 0)
    geo = grid.geometry_mapper
    x = grid.row_header_width + geo.col_pos(col)
    y = grid.col_header_height + geo.row_pos(row)
    sheet = book.sheets[0].geometry
    return grid.viewport().grab().toImage().copy(x, y, sheet.col_size(col) - 1, sheet.row_size(row))


def _columns(img: QImage, wanted) -> list[int]:
    """The columns beside the axis that have a pixel for which ``wanted`` holds.

    The number at the right is left out: subpixel rendering gives its edges a colour.
    """
    return [
        x
        for x in range(img.width() // 2)
        if any(wanted(img.pixelColor(x, y)) for y in range(2, img.height() - 2))
    ]


def _is_red(c: QColor) -> bool:
    return c.red() > 200 and c.green() < 235 and c.red() - c.green() > 20


def test_bars_start_at_zero_on_either_side() -> None:
    bars = _bars([-10, -5, 0, 50], _automatic())
    assert [b["axis_frac"] for b in bars] == pytest.approx([1 / 6] * 4)
    assert [b["bar_frac"] for b in bars] == pytest.approx([-1 / 6, -1 / 12, 0.0, 5 / 6])


@pytest.mark.parametrize("values", [[1, 2, 4], [-4, -2, -1], [0, 3, 5]])
def test_a_range_of_one_sign_has_no_axis(values) -> None:
    assert all("axis_frac" not in bar for bar in _bars(values, _automatic()))


def test_axis_in_the_middle_of_the_cell() -> None:
    bars = _bars([-2, 0, 4], _automatic(axis_position="middle"))
    assert [b["axis_frac"] for b in bars] == [0.5] * 3
    assert [b["bar_frac"] for b in bars] == pytest.approx([-0.25, 0.0, 0.5])
    assert _bars([1, 4], _automatic(axis_position="middle"))[1]["bar_frac"] == 0.5
    assert "axis_frac" not in _bars([0, 0], _automatic(axis_position="middle"))[0]


def test_no_axis_when_the_file_asks_for_none() -> None:
    assert "axis_frac" not in _bars([-2, 4], _automatic(axis_position="none"))[0]


def test_numbers_past_fixed_ends_stay_in_the_cell() -> None:
    bar = DataBarRule(cfvos=[CFVO("num", -10), CFVO("num", 10)], max_len=1.0)
    lengths = [b["bar_frac"] for b in _bars([-99, 99], bar)]
    assert lengths == pytest.approx([-0.5, 0.5])


def test_colours_of_negative_bars() -> None:
    own = _automatic(color="#00FF00", border_color="#008000", neg_border_color="#800000")
    assert _bars([-1, 1], own)[0]["border_color"] == "#008000"
    own.neg_border_same_as_pos = False
    negative, positive = _bars([-1, 1], own)
    assert (negative["color"], negative["border_color"]) == ("#FF0000", "#800000")
    assert (positive["color"], positive["border_color"]) == ("#00FF00", "#008000")
    own.neg_same_as_pos = True
    assert _bars([-1, 1], own)[0]["color"] == "#00FF00"


def test_an_excel_2007_rule_keeps_its_bars() -> None:
    """Without the 2010 extension there is no axis."""
    book = _book([-1, 1], DataBarRule(cfvos=[CFVO("min"), CFVO("max")], axis_position="none"))
    assert "axis_frac" not in evaluate_cf_for_cell(book.sheets[0], 0, 0).data_bar


def test_samples_are_read() -> None:
    sheet = read_xlsx(NEW_STYLE).sheets[0]
    bars = [evaluate_cf_for_cell(sheet, r, 4).data_bar for r in range(1, 17)]
    assert min(bars, key=lambda b: b["bar_frac"]) is bars[15]  # -10
    assert bars[11]["bar_frac"] == 0  # 0
    assert {b["axis_color"] for b in bars} == {"#000000"}
    assert bars[15]["border_color"] == "#FF0000"
    assert bars[0]["border_color"] == "#63C384"

    sheet = read_xlsx(THEME).sheets[0]
    bars = [evaluate_cf_for_cell(sheet, r, 5).data_bar for r in range(3, 11)]
    assert [b["bar_frac"] for b in bars] == pytest.approx(
        [n / 7 for n in range(-3, 5)][2::-1] + [n / 7 for n in range(5)]
    )


def test_negative_bars_are_painted_left_of_the_axis(qtbot) -> None:
    longest = _columns(_cell_image(qtbot, read_xlsx(NEW_STYLE), 16, 4), _is_red)
    shorter = _columns(_cell_image(qtbot, read_xlsx(NEW_STYLE), 15, 4), _is_red)
    assert len(longest) > len(shorter) > 2
    assert longest[-1] == shorter[-1] and longest[0] < shorter[0]
    empty = _cell_image(qtbot, read_xlsx(NEW_STYLE), 12, 4)
    assert not _columns(empty, _is_red)
    axis = longest[-1] + 1
    ink = [empty.pixelColor(axis, y).lightness() < 100 for y in range(empty.height())]
    assert any(ink) and not all(ink)  # a dashed line


@pytest.mark.parametrize(("path", "count"), [(NEW_STYLE, 1), (THEME, 1)])
def test_options_survive_writing_the_rules_anew(tmp_path, path, count) -> None:
    book = read_xlsx(path)
    before = [r.data_bar for cf in book.sheets[0].conditional_formats for r in cf.rules]
    before = [bar for bar in before if bar]
    book.sheets[0].extra["cf_dirty"] = True
    out = tmp_path / "out.xlsx"
    write_xlsx(book, out)
    after = [r.data_bar for cf in read_xlsx(out).sheets[0].conditional_formats for r in cf.rules]
    after = [bar for bar in after if bar]
    assert len(before) == count
    for old, new in zip(before, after, strict=True):
        for name in (
            "axis_position",
            "axis_color",
            "neg_color",
            "neg_border_color",
            "neg_same_as_pos",
            "neg_border_same_as_pos",
        ):
            if name == "neg_border_color" and not old.border:
                continue  # a bar without a border has no colour for it
            assert getattr(new, name) == getattr(old, name), name


@pytest.mark.parametrize("position", ["middle", "none"])
def test_stated_axis_positions_are_written(tmp_path, position) -> None:
    book = _book([-1, 2], _automatic(axis_position=position, neg_same_as_pos=True))
    out = tmp_path / "out.xlsx"
    write_xlsx(book, out)
    bar = read_xlsx(out).sheets[0].conditional_formats[0].rules[0].data_bar
    assert (bar.axis_position, bar.neg_same_as_pos) == (position, True)


@pytest.mark.parametrize("path", [NEW_STYLE, THEME])
def test_untouched_files_keep_their_parts(tmp_path, path) -> None:
    out = tmp_path / "out.xlsx"
    write_xlsx(read_xlsx(path), out)
    with zipfile.ZipFile(path) as old, zipfile.ZipFile(out) as new:
        assert set(old.namelist()) <= set(new.namelist())
        name = "xl/worksheets/sheet1.xml"
        bar = old.read(name).split(b"<x14:dataBar")[1].split(b">")[0]
        assert bar in new.read(name)
