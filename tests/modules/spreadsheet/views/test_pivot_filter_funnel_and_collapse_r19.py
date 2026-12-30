# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1291: PivotTable headers show filters and sort orders, and [-] stands beside its item."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.spreadsheet.io.xlsx_pivot_view import parse_pivot_view
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.models.pivot_view import (
    OUTLINE_BUTTON_INSET,
    FilterMark,
    PivotView,
)
from atboffice.modules.spreadsheet.models.sheet_model import CellData, SheetDataModel
from atboffice.modules.spreadsheet.models.structure import shift_rows
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.modules.spreadsheet.views import grid_paint_overlays
from atboffice.modules.spreadsheet.views.filter_glyphs import (
    paint_filter_button,
    paint_filter_funnel,
    paint_sort_arrow,
)
from atboffice.modules.spreadsheet.views.grid_viewport import GridViewport

FIXTURE = (
    Path(__file__).parents[3]
    / "docs/excel/craft/libreoffice__23a3f3409571__pivottable_date_field_filter.xlsx"
)
HIDDEN = '<items count="2"><item x="0"/><item h="1" x="1"/></items>'
SHOWN = '<items count="2"><item x="0"/><item x="1"/></items>'


def _sample_sheet() -> SheetDataModel:
    (sheet,) = [s for s in read_xlsx(FIXTURE).sheets if s.pivot_views]
    return sheet


def _grid(qtbot, sheet: SheetDataModel) -> GridViewport:
    grid = GridViewport(model=sheet)
    qtbot.addWidget(grid)
    grid.resize(700, 300)
    return grid


def _parse(fields: list[str], rows: str = "", cols: str = "", rest: str = "") -> PivotView:
    def axis(tag: str, numbers: str) -> str:
        inner = "".join(f'<field x="{n}"/>' for n in numbers.split())
        return f"<{tag}>{inner}</{tag}>" if numbers else ""

    view = parse_pivot_view(
        (
            '<pivotTableDefinition xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<location ref="A5:F9" firstHeaderRow="1" firstDataRow="2" firstDataCol="1"/>'
            f"<pivotFields>{''.join(fields)}</pivotFields>"
            f"{axis('rowFields', rows)}{axis('colFields', cols)}{rest}</pivotTableDefinition>"
        ).encode()
    )
    assert view is not None
    return view


def test_the_marks_of_the_sample() -> None:
    (view,) = _sample_sheet().pivot_views
    assert view.filter_marks == {
        (3, 0): FilterMark(filtered=True, descending=False),
        (3, 1): FilterMark(filtered=True),
        (3, 2): FilterMark(filtered=True),
    }


def test_the_sample_is_painted_with_funnels(qtbot, monkeypatch: pytest.MonkeyPatch) -> None:
    funnels: list = []
    monkeypatch.setattr(
        grid_paint_overlays,
        "paint_filter_funnel",
        lambda _p, _x, _y, _s, down: funnels.append(down),
    )
    monkeypatch.setattr(
        grid_paint_overlays, "paint_filter_button", lambda *_a: pytest.fail("plain")
    )
    _grid(qtbot, _sample_sheet()).grab()
    assert funnels[:3] == [False, None, None]


def test_buttons_stand_beside_right_aligned_items(qtbot, monkeypatch: pytest.MonkeyPatch) -> None:
    sheet = _sample_sheet()
    drawn: list[int] = []
    monkeypatch.setattr(
        grid_paint_overlays, "paint_outline_button", lambda _p, x, _y: drawn.append(x)
    )
    grid = _grid(qtbot, sheet)
    grid.grab()
    for c in (0, 1):
        cell = grid.cell_rect(4, c)
        text_w = grid._right_aligned_text_width(4, c)
        text_left = cell.left() + sheet.geometry.col_size(c) - 3 - text_w
        assert drawn[c] == pytest.approx(text_left - OUTLINE_BUTTON_INSET, abs=1)
        assert drawn[c] > cell.left() + 5


def _item_sheet(value: object, width: int = 120, **look) -> SheetDataModel:
    sheet = SheetDataModel("P")
    sheet.set_cell(1, 0, CellData(value=value, **look))
    sheet.geometry.set_col_width(0, width)
    view = PivotView(name="P", r1=0, c1=0, r2=2, c2=1, first_data_row=1)
    view.buttons = [(1, 0)]
    sheet.pivot_views = [view]
    return sheet


@pytest.mark.parametrize(
    ("value", "width", "look"),
    [
        ("Item", 120, {}),
        ("Item", 120, {"align_h": "center"}),
        (123456, 50, {}),  # fills the cell
        (12, 120, {"align_h": "left"}),
        (12, 120, {"wrap_text": True}),
    ],
)
def test_other_buttons_stay_at_the_left_edge(
    qtbot, monkeypatch: pytest.MonkeyPatch, value, width: int, look: dict
) -> None:
    drawn: list[int] = []
    monkeypatch.setattr(
        grid_paint_overlays, "paint_outline_button", lambda _p, x, _y: drawn.append(x)
    )
    grid = _grid(qtbot, _item_sheet(value, width, **look))
    grid.grab()
    assert drawn[0] - grid.row_header_width == 3


def test_a_right_aligned_item_reaches_the_right_edge(qtbot) -> None:
    def right_ink(buttons: bool) -> int:
        sheet = _item_sheet(12)
        if not buttons:
            sheet.pivot_views[0].buttons = []
        grid = _grid(qtbot, sheet)
        cell = grid.cell_rect(1, 0)
        image = QImage(400, 200, QImage.Format.Format_RGB32)
        image.fill(QColor("white"))
        painter = QPainter(image)
        grid._paint_cell_item_text(
            painter, 1, 0, sheet.cells[(1, 0)], None, cell, None, 0, 0, 5, {}
        )
        painter.end()
        return max(
            x for x in range(400) for y in range(200) if image.pixelColor(x, y).lightness() < 128
        )

    assert right_ink(True) == right_ink(False)


def test_filters_and_orders_are_read_from_every_field() -> None:
    fields = [
        f'<pivotField axis="axisRow" sortType="descending">{SHOWN}</pivotField>',
        f'<pivotField axis="axisRow" sortType="ascending">{HIDDEN}</pivotField>',
        f'<pivotField axis="axisCol">{SHOWN}</pivotField>',
        f'<pivotField axis="axisCol" compact="0">{SHOWN}</pivotField>',
        f'<pivotField axis="axisCol">{SHOWN}</pivotField>',
    ]
    label_filter = '<filters><filter fld="3" type="captionBeginsWith" id="1"/></filters>'
    # compact row fields share a button: any filter counts, and the order of the first field
    view = _parse(fields, rows="0 1", cols="2 3 4", rest=label_filter)
    marks = view.filter_marks
    assert marks[(5, 0)] == FilterMark(filtered=True, descending=True)
    assert marks[(4, 1)] == FilterMark(filtered=True)  # fields 2 and 3
    assert marks[(4, 3)] == FilterMark()
    assert _parse(fields, rows="0").filter_marks[(5, 0)] == FilterMark(descending=True)


def test_a_field_after_the_values_field_has_a_button_of_its_own() -> None:
    fields = [
        f'<pivotField axis="axisRow" compact="0" outline="0">{SHOWN}</pivotField>',
        f'<pivotField axis="axisCol" compact="0" outline="0">{HIDDEN}</pivotField>',
    ]
    view = _parse(fields, rows="0", cols="-2 1")
    assert (4, 2) in view.filter_cells and view.filter_marks[(4, 2)].filtered
    assert (4, 1) not in view.filter_marks


def test_report_filters_are_marked_and_move_with_their_cells() -> None:
    fields = [
        f'<pivotField axis="axisRow">{SHOWN}</pivotField>',
        f'<pivotField axis="axisPage">{HIDDEN}</pivotField>',
        f'<pivotField axis="axisPage">{SHOWN}</pivotField>',
    ]
    pages = '<pageFields count="2"><pageField fld="1"/><pageField fld="2"/></pageFields>'
    view = _parse(fields, rows="0", rest=pages)
    assert view.page_cells == [(1, 1), (2, 1)]
    assert view.filter_marks[(1, 1)].filtered and (2, 1) not in view.filter_marks
    assert view.moved(2, 3).filter_marks[(3, 4)].filtered

    book = WorkbookModel()
    book.sheets[0].pivot_views = [view]
    shift_rows(book, book.sheets[0], 2, 1)  # between the two report filters
    (after,) = book.sheets[0].pivot_views
    assert after.page_cells == [(1, 1), (3, 1)]
    assert {cell for cell, mark in after.filter_marks.items() if mark.filtered} == {(1, 1)}


@pytest.mark.parametrize("size", [12, 14, 16])
def test_the_buttons_differ_and_stay_in_their_square(qapp, size: int) -> None:
    def image(draw) -> QImage:
        img = QImage(30, 30, QImage.Format.Format_RGB32)
        img.fill(QColor("white"))
        painter = QPainter(img)
        draw(painter)
        painter.end()
        return img

    def sorted_button(painter: QPainter, down: bool) -> None:
        paint_filter_button(painter, 6, 6, size, arrow=False)
        paint_sort_arrow(painter, 6, 6, size, down)

    images = [
        image(lambda p: paint_filter_button(p, 6, 6, size)),
        image(lambda p: sorted_button(p, False)),
        image(lambda p: sorted_button(p, True)),
        image(lambda p: paint_filter_funnel(p, 6, 6, size)),
        image(lambda p: paint_filter_funnel(p, 6, 6, size, False)),
        image(lambda p: paint_filter_funnel(p, 6, 6, size, True)),
    ]
    for i, img in enumerate(images):
        assert all(img != other for other in images[i + 1 :])
        for x in range(30):
            for y in range(30):
                if not (6 <= x < 6 + size and 6 <= y < 6 + size):
                    assert img.pixelColor(x, y).name() == "#ffffff"
