# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Tests for AutoFill sequence extrapolation engine and fill handle GUI interactions."""

import datetime

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QMouseEvent

from atboffice.drawing.numfmt import date_to_serial, serial_to_parts
from atboffice.modules.spreadsheet.models.selection_model import (
    SelectionRange,
)
from atboffice.modules.spreadsheet.models.sheet_model import CellData, SheetDataModel
from atboffice.modules.spreadsheet.views.autofill import AutoFillEngine
from atboffice.modules.spreadsheet.views.grid_viewport import GridViewport, HitZone


# -----------------------------------------------------------------------------
# Unit Tests for AutoFillEngine
# -----------------------------------------------------------------------------
def test_autofill_single_number_no_ctrl():
    """Single numeric cell without Ctrl should duplicate (copy) the value."""
    model = SheetDataModel()
    model.set_cell(0, 0, CellData(value=42))

    src = SelectionRange(0, 0, 0, 0)
    dest = SelectionRange(0, 0, 3, 0)  # Down 3 rows
    AutoFillEngine.auto_fill(model, src, dest, mode="auto", ctrl_pressed=False)

    for r in range(4):
        assert model.get_cell_value(r, 0) == 42


def test_autofill_single_number_with_ctrl():
    """Single numeric cell with Ctrl should increment by 1."""
    model = SheetDataModel()
    model.set_cell(0, 0, CellData(value=10))

    src = SelectionRange(0, 0, 0, 0)
    dest = SelectionRange(0, 0, 4, 0)  # Down 4 rows
    AutoFillEngine.auto_fill(model, src, dest, mode="auto", ctrl_pressed=True)

    assert [model.get_cell_value(r, 0) for r in range(5)] == [10, 11, 12, 13, 14]


def test_autofill_multiple_numbers_linear_trend():
    """Multiple numeric cells should automatically compute linear trend step."""
    model = SheetDataModel()
    model.set_cell(0, 0, CellData(value=5))
    model.set_cell(1, 0, CellData(value=10))

    src = SelectionRange(0, 0, 1, 0)
    dest = SelectionRange(0, 0, 4, 0)
    AutoFillEngine.auto_fill(model, src, dest, mode="auto", ctrl_pressed=False)

    assert [model.get_cell_value(r, 0) for r in range(5)] == [5, 10, 15, 20, 25]


def test_autofill_horizontal_and_reverse_directions():
    """AutoFill should support rightward, upward, and leftward fills."""
    # Rightward fill
    model = SheetDataModel()
    model.set_cell(0, 0, CellData(value=1))
    model.set_cell(0, 1, CellData(value=2))
    AutoFillEngine.auto_fill(model, SelectionRange(0, 0, 0, 1), SelectionRange(0, 0, 0, 4))
    assert [model.get_cell_value(0, c) for c in range(5)] == [1, 2, 3, 4, 5]

    # Upward fill (reverse vertical)
    model2 = SheetDataModel()
    model2.set_cell(3, 0, CellData(value=40))
    model2.set_cell(4, 0, CellData(value=50))
    AutoFillEngine.auto_fill(model2, SelectionRange(3, 0, 4, 0), SelectionRange(0, 0, 4, 0))
    assert [model2.get_cell_value(r, 0) for r in range(5)] == [
        10,
        20,
        30,
        40,
        50,
    ]

    # Leftward fill (reverse horizontal)
    model3 = SheetDataModel()
    model3.set_cell(0, 3, CellData(value=4))
    model3.set_cell(0, 4, CellData(value=5))
    AutoFillEngine.auto_fill(model3, SelectionRange(0, 3, 0, 4), SelectionRange(0, 0, 0, 4))
    assert [model3.get_cell_value(0, c) for c in range(5)] == [1, 2, 3, 4, 5]


def test_autofill_text_with_numbers():
    """Numbered text like 'Item 1' or 'Q01' should increment maintaining zero-padding."""
    model = SheetDataModel()
    model.set_cell(0, 0, CellData(value="Item 1"))
    AutoFillEngine.auto_fill(model, SelectionRange(0, 0, 0, 0), SelectionRange(0, 0, 2, 0))
    assert [model.get_cell_value(r, 0) for r in range(3)] == [
        "Item 1",
        "Item 2",
        "Item 3",
    ]

    # Zero-padded
    model2 = SheetDataModel()
    model2.set_cell(0, 0, CellData(value="Section 08"))
    model2.set_cell(1, 0, CellData(value="Section 09"))
    AutoFillEngine.auto_fill(model2, SelectionRange(0, 0, 1, 0), SelectionRange(0, 0, 3, 0))
    assert [model2.get_cell_value(r, 0) for r in range(4)] == [
        "Section 08",
        "Section 09",
        "Section 10",
        "Section 11",
    ]


def test_autofill_builtin_lists():
    """Built-in weekday and month lists (English & Chinese) should cycle smoothly."""
    # English days
    model = SheetDataModel()
    model.set_cell(0, 0, CellData(value="Fri"))
    AutoFillEngine.auto_fill(model, SelectionRange(0, 0, 0, 0), SelectionRange(0, 0, 3, 0))
    assert [model.get_cell_value(r, 0) for r in range(4)] == [
        "Fri",
        "Sat",
        "Sun",
        "Mon",
    ]

    # Chinese days
    model2 = SheetDataModel()
    model2.set_cell(0, 0, CellData(value="周五"))
    AutoFillEngine.auto_fill(model2, SelectionRange(0, 0, 0, 0), SelectionRange(0, 0, 3, 0))
    assert [model2.get_cell_value(r, 0) for r in range(4)] == [
        "周五",
        "周六",
        "周日",
        "周一",
    ]


def test_autofill_formulas_relative_and_absolute_references():
    """Formulas should adjust relative references while preserving absolute references."""
    model = SheetDataModel()
    # Formula =A1+$B$1
    model.set_cell(0, 2, CellData(value=0, formula="=A1+$B$1"))

    # Fill down 2 rows
    src = SelectionRange(0, 2, 0, 2)
    dest = SelectionRange(0, 2, 2, 2)
    AutoFillEngine.auto_fill(model, src, dest)

    assert model.get_cell(0, 2).formula == "=A1+$B$1"
    assert model.get_cell(1, 2).formula == "=A2+$B$1"
    assert model.get_cell(2, 2).formula == "=A3+$B$1"


def test_autofill_shrink_clears_contracted_cells():
    """Dragging fill handle backwards (shrink) clears cells outside new dest."""
    model = SheetDataModel()
    for r in range(4):
        model.set_cell(r, 0, CellData(value=r))

    src = SelectionRange(0, 0, 3, 0)
    dest = SelectionRange(0, 0, 1, 0)
    AutoFillEngine.auto_fill(model, src, dest)

    assert model.get_cell_value(0, 0) == 0
    assert model.get_cell_value(1, 0) == 1
    assert model.get_cell(2, 0) is None
    assert model.get_cell(3, 0) is None


def _fill_dates(source, count, *, mode="auto", back=False, across=False):
    """Fill ``count`` cells from ISO ``source`` dates; return the new dates, nearest first."""
    n = len(source)
    start = count if back else 0

    def rng(a, b):
        return SelectionRange(0, a, 0, b) if across else SelectionRange(a, 0, b, 0)

    def pos(i):
        return (0, i) if across else (i, 0)

    model = SheetDataModel()
    for i, text in enumerate(source):
        d = datetime.date.fromisoformat(text)
        serial = date_to_serial(d.year, d.month, d.day)
        model.set_cell(*pos(start + i), CellData(value=serial, format_code="yyyy-mm-dd"))
    AutoFillEngine.auto_fill(
        model, rng(start, start + n - 1), rng(0, n + count - 1), mode=mode, ctrl_pressed=False
    )
    filled = range(count - 1, -1, -1) if back else range(n, n + count)
    parts = [serial_to_parts(model.get_cell_value(*pos(i))) for i in filled]
    return [f"{p.year:04d}-{p.month:02d}-{p.day:02d}" for p in parts]


def test_autofill_dates_one_month_apart_reported_case():
    model = SheetDataModel()
    model.set_cell(0, 0, CellData(value=39448, format_code="yyyy-mm-dd"))
    model.set_cell(1, 0, CellData(value=39479, format_code="yyyy-mm-dd"))
    AutoFillEngine.auto_fill(model, SelectionRange(0, 0, 1, 0), SelectionRange(0, 0, 4, 0))
    # 2008-03-01, 2008-04-01, 2008-05-01
    assert [model.get_cell_value(r, 0) for r in range(2, 5)] == [39508, 39539, 39569]


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        # Months, quarters, descending
        (["2007-02-01", "2007-03-01"], ["2007-04-01", "2007-05-01"]),
        (["2008-01-15", "2008-04-15"], ["2008-07-15", "2008-10-15"]),
        (["2008-03-01", "2008-02-01"], ["2008-01-01", "2007-12-01"]),
        # Years: 365 and 366 days, several years, Feb 29
        (["2006-05-01", "2007-05-01"], ["2008-05-01", "2009-05-01"]),
        (["2008-01-01", "2009-01-01"], ["2010-01-01", "2011-01-01"]),
        (["2004-01-01", "2008-01-01"], ["2012-01-01", "2016-01-01"]),
        (["2008-02-29", "2009-02-28"], ["2010-02-28", "2011-02-28", "2012-02-29"]),
        # Steps in days that are as long as a month or a year
        (["2008-01-01", "2008-01-29"], ["2008-02-26", "2008-03-25"]),
        (["2008-01-01", "2008-01-31"], ["2008-03-01", "2008-03-31"]),
        (["2007-01-29", "2007-02-28"], ["2007-03-30", "2007-04-29"]),
        (["2008-01-01", "2008-12-31"], ["2009-12-31", "2010-12-31"]),
        # Same date twice
        (["2008-01-01", "2008-01-01"], ["2008-01-01", "2008-01-01"]),
        # Month ends
        (["2008-01-31", "2008-02-29"], ["2008-03-31", "2008-04-30"]),
        (["2008-04-30", "2008-05-31"], ["2008-06-30", "2008-07-31"]),
        # More than two cells
        (["2008-01-01", "2008-02-01", "2008-03-01"], ["2008-04-01", "2008-05-01"]),
        (["2007-01-30", "2007-02-28", "2007-03-30"], ["2007-04-30", "2007-05-30"]),
        (["2008-01-01", "2008-01-02", "2008-01-03"], ["2008-01-04", "2008-01-05"]),
        # Uneven months are not a month series: the first step in days, as before
        (["2008-01-01", "2008-02-01", "2008-04-01"], ["2008-05-02", "2008-06-02"]),
    ],
)
def test_autofill_date_step_detection(source, expected):
    assert _fill_dates(source, len(expected)) == expected


@pytest.mark.parametrize("across", [False, True])
def test_autofill_month_series_up_and_left(across):
    assert _fill_dates(["2008-03-01", "2008-04-01"], 3, back=True, across=across) == [
        "2008-02-01",
        "2008-01-01",
        "2007-12-01",
    ]
    assert _fill_dates(["2008-03-31", "2008-04-30"], 2, back=True, across=across) == [
        "2008-02-29",
        "2008-01-31",
    ]


@pytest.mark.parametrize(
    ("mode", "source", "expected"),
    [
        ("months", ["2008-01-01", "2008-03-01"], ["2008-05-01", "2008-07-01"]),
        ("months", ["2008-01-31", "2008-02-29"], ["2008-03-31", "2008-04-30"]),
        ("months", ["2008-01-10", "2008-02-20"], ["2008-03-20", "2008-04-20"]),
        ("years", ["2006-01-01", "2008-01-01"], ["2010-01-01", "2012-01-01"]),
        ("days", ["2008-01-01", "2008-02-01"], ["2008-03-03", "2008-04-03"]),
        # A single cell steps by one unit
        ("auto", ["2008-01-31"], ["2008-02-01", "2008-02-02"]),
        ("months", ["2008-01-31"], ["2008-02-29", "2008-03-31"]),
        ("years", ["2008-02-29"], ["2009-02-28", "2010-02-28"]),
    ],
)
def test_autofill_explicit_date_modes(mode, source, expected):
    assert _fill_dates(source, len(expected), mode=mode) == expected


def test_autofill_month_series_keeps_time_of_day():
    model = SheetDataModel()
    model.set_cell(0, 0, CellData(value=39448.75, format_code="yyyy-mm-dd hh:mm"))
    model.set_cell(1, 0, CellData(value=39479.75, format_code="yyyy-mm-dd hh:mm"))
    AutoFillEngine.auto_fill(model, SelectionRange(0, 0, 1, 0), SelectionRange(0, 0, 2, 0))
    assert model.get_cell_value(2, 0) == 39508.75


def test_autofill_year_series_past_last_date_leaves_cells_empty():
    model = SheetDataModel()
    for r, y in enumerate((9997, 9998)):
        model.set_cell(r, 0, CellData(value=date_to_serial(y, 1, 1), format_code="yyyy-mm-dd"))
    AutoFillEngine.auto_fill(model, SelectionRange(0, 0, 1, 0), SelectionRange(0, 0, 4, 0))
    assert model.get_cell_value(2, 0) == date_to_serial(9999, 1, 1)
    assert model.get_cell(3, 0) is None
    assert model.get_cell(4, 0) is None


# -----------------------------------------------------------------------------
# GUI Viewport Hit Testing and Interaction Tests
# -----------------------------------------------------------------------------
def test_fill_handle_hit_test(qtbot):
    """Viewport should detect HitZone.FILL_HANDLE within 4px of bottom-right corner."""
    viewport = GridViewport()
    qtbot.addWidget(viewport)
    viewport.resize(600, 400)
    viewport.show()

    viewport.selection.select_cell(0, 0)
    # Cell (0, 0) bounds
    # Fill handle sits at the cell's bottom-right corner:
    # (row_header_width + col_pos(1), col_header_height + row_pos(1)).
    fx, fy = viewport.row_header_width + 64, viewport.col_header_height + 20
    hit = viewport.hit_test(fx, fy)
    assert hit.zone == HitZone.FILL_HANDLE

    # Outside threshold (+10px) should not be FILL_HANDLE
    hit_outside = viewport.hit_test(fx + 15, fy)
    assert hit_outside.zone != HitZone.FILL_HANDLE


def test_fill_handle_hover_cursor(qtbot):
    """Hovering over fill handle should set cursor to CrossCursor."""
    viewport = GridViewport()
    qtbot.addWidget(viewport)
    viewport.resize(600, 400)
    viewport.show()

    viewport.selection.select_cell(0, 0)
    # Trigger mouseMove at the fill handle position
    pos = QPointF(viewport.row_header_width + 64, viewport.col_header_height + 20)
    event = QMouseEvent(
        QMouseEvent.Type.MouseMove,
        pos,
        pos,
        Qt.MouseButton.NoButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    viewport.mouseMoveEvent(event)

    assert viewport.viewport().cursor().shape() == Qt.CursorShape.CrossCursor


def test_fill_handle_drag_and_release(qtbot):
    """Dragging fill handle down 2 rows should extend data and select new range."""
    viewport = GridViewport()
    qtbot.addWidget(viewport)
    viewport.resize(600, 400)
    viewport.show()

    viewport.model.set_cell(0, 0, CellData(value=100))
    viewport.selection.select_cell(0, 0)

    # 1. Mouse Press on fill handle
    fx, fy = viewport.row_header_width + 64, viewport.col_header_height + 20
    p1 = QPointF(fx, fy)
    press_event = QMouseEvent(
        QMouseEvent.Type.MouseButtonPress,
        p1,
        p1,
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.ControlModifier,  # Ctrl to increment
    )
    viewport.mousePressEvent(press_event)
    assert viewport._drag_mode == HitZone.FILL_HANDLE

    # 2. Mouse Move down into row 2
    p2 = QPointF(fx, fy + 33)
    move_event = QMouseEvent(
        QMouseEvent.Type.MouseMove,
        p2,
        p2,
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.ControlModifier,
    )
    viewport.mouseMoveEvent(move_event)
    assert viewport._fill_preview_range is not None
    assert viewport._fill_preview_range.max_r >= 1

    # 3. Mouse Release
    release_event = QMouseEvent(
        QMouseEvent.Type.MouseButtonRelease,
        p2,
        p2,
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.ControlModifier,
    )
    viewport.mouseReleaseEvent(release_event)

    # Assert drag ended, new range selected, and cells filled
    assert viewport._drag_mode == HitZone.NONE
    assert viewport.selection.primary_range.max_r >= 1
    assert viewport.model.get_cell_value(0, 0) == 100
    assert viewport.model.get_cell_value(1, 0) == 101
