# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""w:bidiVisual tables run from right to left on the page and under the mouse (#1088)."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QPoint

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.layout.pagination import paginate_document
from atboffice.modules.writer.layout.table_layout import layout_table
from atboffice.modules.writer.models.document import Document, Paragraph, Table, reindex
from atboffice.modules.writer.models.properties import BorderProperties
from atboffice.modules.writer.models.table import create_simple_table
from atboffice.modules.writer.views.canvas_view import WriterCanvasView
from atboffice.modules.writer.views.caret_controller import DocPos
from atboffice.modules.writer.views.rulers.markers import table_column_markers
from atboffice.vfs import etree as ET

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
RTL = Path(__file__).parents[3] / "docs/word/craft/libreoffice__8fc77c033a5f__table-rtl.docx"


def _table(rtl: bool | None = True, rows: int = 2) -> tuple[Document, Table]:
    doc = Document()
    table = create_simple_table(rows, 3, col_widths=[60.0, 90.0, 120.0])
    table.tbl_pr.bidi_visual = rtl
    doc.main.blocks = [Paragraph(), table, Paragraph()]
    reindex(doc)
    return doc, table


def _spans(doc: Document, table: Table, row: int = 0) -> list[tuple[float, float]]:
    return [(c.x, c.x + c.width) for c in layout_table(table, 468.0, doc).rows[row].cells]


def _saved_flags(doc: Document, path: Path) -> list[dict[str, str]]:
    write_docx(doc, str(path))
    with zipfile.ZipFile(path) as z:
        root = ET.fromstring(z.read("word/document.xml"))
    return [dict(el.attrib) for el in root.iter(f"{W}bidiVisual")]


def test_file_shows_its_first_column_on_the_right(tmp_path: Path) -> None:
    doc = read_docx(RTL)
    table = next(b for b in doc.main.blocks if isinstance(b, Table))
    assert table.tbl_pr.bidi_visual is True
    for row in layout_table(table, 468.0, doc).rows:
        first, second = row.cells
        assert first.cell is row.row.cells[0]
        assert second.x == pytest.approx(0.0)
        assert first.x == pytest.approx(second.x + second.width)
    assert _saved_flags(doc, tmp_path / "rtl.docx") == [{}]
    again = read_docx(tmp_path / "rtl.docx")
    assert next(b for b in again.main.blocks if isinstance(b, Table)).tbl_pr.bidi_visual is True


@pytest.mark.parametrize("value", [None, False])
def test_other_tables_run_from_the_left(value: bool | None, tmp_path: Path) -> None:
    doc, table = _table(value)
    assert _spans(doc, table) == [(0.0, 60.0), (60.0, 150.0), (150.0, 270.0)]
    flags = _saved_flags(doc, tmp_path / "ltr.docx")
    assert flags == ([] if value is None else [{f"{W}val": "0"}])
    saved = read_docx(io.BytesIO((tmp_path / "ltr.docx").read_bytes()))
    assert next(b for b in saved.main.blocks if isinstance(b, Table)).tbl_pr.bidi_visual is value


def test_spanned_cells_and_borders_are_mirrored() -> None:
    doc, table = _table()
    thick = BorderProperties(val="single", sz=3.0)
    table.tbl_pr.borders = {"left": thick}
    del table.rows[0].cells[1]
    table.rows[0].cells[0].tc_pr.grid_span = 2
    assert _spans(doc, table) == [(120.0, 270.0), (0.0, 120.0)]
    assert _spans(doc, table, 1) == [(210.0, 270.0), (120.0, 210.0), (0.0, 120.0)]
    first, _middle, last = layout_table(table, 468.0, doc).rows[1].cells
    assert first.borders["right"].sz == 3.0 and first.borders["left"].val == "none"
    assert last.borders["right"].val == "none"


def test_a_change_of_direction_is_laid_out_again() -> None:
    doc, table = _table(None)
    paginate_document(doc)
    table.tbl_pr.bidi_visual = True
    page = paginate_document(doc).pages[0]
    (tl,) = [f.table_layout for f in page.regions[0].columns[0].fragments if f.table_layout]
    assert tl.rows[0].cells[0].x == pytest.approx(210.0)


@pytest.fixture
def canvas(qtbot: Any) -> WriterCanvasView:
    doc, table = _table()
    view = WriterCanvasView(doc)
    qtbot.addWidget(view)
    view.resize(1000, 700)
    view.show()
    view.controller.set_pos(DocPos(table.rows[0].cells[0].blocks[0].id, 0))
    return view


def _tbl(canvas: WriterCanvasView) -> Table:
    return next(b for b in canvas.doc.main.blocks if isinstance(b, Table))


def test_ruler_and_resize_handles_follow_the_shown_columns(canvas: WriterCanvasView) -> None:
    marks = table_column_markers(canvas, 0)
    assert [round(b - a) for a, b in zip(marks, marks[1:])] == [120, 90, 60]
    page = canvas.pagination.pages[0]
    frag = next(f for f in page.regions[0].columns[0].fragments if f.table_layout)
    rect = canvas._page_slots_cache[0][0]
    y = rect.top() + canvas.pt_to_px(page.body_top + frag.top + 5.0)
    x = rect.left() + canvas.pt_to_px(page.body_left + frag.table_layout.x + 120.0)
    at = QPoint(
        round(x - canvas.horizontalScrollBar().value()),
        round(y - canvas.verticalScrollBar().value()),
    )
    hit = canvas._hit_test_table_divider(at)
    assert hit is not None
    assert (hit["kind"], hit["index"], hit["initial_size"]) == ("col", 2, 120.0)


@pytest.mark.parametrize(("left", "at"), [(True, 1), (False, 0)])
def test_new_columns_go_to_the_side_asked_for(
    canvas: WriterCanvasView, left: bool, at: int
) -> None:
    first = _tbl(canvas).rows[0].cells[0].blocks[0].id
    canvas.insert_table_col(left=left)
    cells = _tbl(canvas).rows[0].cells
    assert len(cells) == 4
    assert cells[0 if at else 1].blocks[0].id == first
