# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""A vertically merged cell has the borders of all the cells it is made of (#1109)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.layout.table_layout import CellLayout, layout_table
from atboffice.modules.writer.models.document import Document, Paragraph, Table, reindex
from atboffice.modules.writer.models.properties import BorderProperties
from atboffice.modules.writer.models.table import create_simple_table, merge_cells, set_cell_borders
from atboffice.modules.writer.views.canvas_view import WriterCanvasView

CRAFT = Path(__file__).parents[3] / "docs/word/craft"
FIXTURE = CRAFT / "libreoffice__094428e1469d__vmerge-cell-border.docx"
NIL = BorderProperties(val="nil")


def _merged(rows: int = 4) -> tuple[Document, Table]:
    """A table with a grid whose second column is one cell from the second row on."""
    doc = Document()
    table = create_simple_table(rows, 2, col_widths=[80.0, 80.0])
    merge_cells(table, 1, rows - 1, 1, 1)
    doc.main.blocks = [Paragraph(), table, Paragraph()]
    reindex(doc)
    return doc, table


def _cell(doc: Document, table: Table) -> CellLayout:
    return layout_table(table, 468.0, doc).rows[1].cells[1]


def _drawn(border: BorderProperties | None) -> bool:
    return border is not None and border.val not in ("none", "nil")


def test_file_has_no_borders_below_its_third_row() -> None:
    doc = read_docx(FIXTURE)
    table = next(b for b in doc.main.blocks if isinstance(b, Table))
    tl = layout_table(table, 468.0, doc)
    cl = tl.rows[1].cells[1]
    assert not _drawn(cl.borders["bottom"])
    assert [(_drawn(left), _drawn(right)) for _t, _b, left, right in cl.side_borders] == [
        (True, False),
        (True, False),
        (False, False),
        (False, False),
    ]
    assert [seg[0] for seg in cl.side_borders] == pytest.approx(
        [row.y - tl.rows[1].y for row in tl.rows[1:]]
    )
    assert cl.side_borders[-1][1] == pytest.approx(cl.height)


def test_a_uniform_merged_cell_is_unchanged() -> None:
    cl = _cell(*_merged())
    assert cl.side_borders == []
    assert all(_drawn(cl.borders[side]) for side in ("top", "left", "bottom", "right"))


def test_a_side_only_the_first_cell_states_goes_all_the_way_down() -> None:
    doc, table = _merged()
    table.rows[1].cells[1].tc_pr.borders["right"] = NIL
    cl = _cell(doc, table)
    assert cl.side_borders == [] and not _drawn(cl.borders["right"])


def test_the_last_cell_sets_the_bottom() -> None:
    doc, table = _merged()
    table.rows[1].cells[1].tc_pr.borders["bottom"] = NIL
    assert _drawn(_cell(doc, table).borders["bottom"])  # as the table says
    table.rows[-1].cells[1].tc_pr.borders["bottom"] = NIL
    assert not _drawn(_cell(doc, table).borders["bottom"])


def test_sides_change_places_in_a_right_to_left_table() -> None:
    doc, table = _merged()
    table.rows[-1].cells[1].tc_pr.borders["left"] = NIL
    table.tbl_pr.bidi_visual = True
    *_rest, last = _cell(doc, table).side_borders
    assert _drawn(last[2]) and not _drawn(last[3])


def test_the_borders_are_painted_row_by_row(qtbot: Any) -> None:
    view = WriterCanvasView(read_docx(FIXTURE))
    qtbot.addWidget(view)
    view.resize(900, 700)
    view.show()
    page = view.pagination.pages[0]
    col = page.regions[0].columns[0]
    frag = next(f for f in col.fragments if f.table_layout)
    tl = frag.table_layout
    image = view.viewport().grab().toImage()
    ratio = image.devicePixelRatio()
    rect = view.page_rect_canvas(0)
    left = rect.left() - view.horizontalScrollBar().value()
    top = rect.top() - view.verticalScrollBar().value()

    def has_line(x: float, y: float) -> bool:
        """Whether something dark is drawn within two pixels of the point (points)."""
        px = left + view.pt_to_px(page.body_left + col.left + tl.x + x)
        py = top + view.pt_to_px(page.body_top + col.top + frag.top + y)
        return any(
            image.pixelColor(int((px + dx) * ratio), int((py + dy) * ratio)).lightness() < 128
            for dx in range(-2, 3)
            for dy in range(-2, 3)
        )

    split = tl.rows[1].cells[1].x
    middles = [row.y + row.height / 2 for row in tl.rows]
    assert [has_line(split, y) for y in middles] == [True, True, True, False, False]
    assert [has_line(tl.width, y) for y in middles] == [True, False, False, False, False]
    assert not has_line(split + 50.0, tl.height)


def test_borders_chosen_for_a_merged_cell_go_all_around_it() -> None:
    doc, table = _merged()
    table.rows[-1].cells[1].tc_pr.borders["left"] = NIL
    pen = BorderProperties(val="double", sz=3.0, color="#FF0000")
    sides = ("top", "left", "bottom", "right")
    set_cell_borders(table, table.rows[1].cells[1], dict.fromkeys(sides, pen))
    cl = _cell(doc, table)
    assert cl.side_borders == []
    assert all(cl.borders[side] == pen for side in sides)
    assert table.rows[0].cells[1].tc_pr.borders == {}
