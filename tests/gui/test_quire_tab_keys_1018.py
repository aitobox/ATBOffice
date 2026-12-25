# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Tab and Shift+Tab reach the document as real key presses and walk its cells (#1018)."""

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLineEdit, QVBoxLayout, QWidget

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.models.document import Document, Paragraph, TextItem, reindex
from atboffice.modules.writer.models.table import Cell, Row, Table
from atboffice.modules.writer.views.canvas_view import WriterCanvasView
from atboffice.modules.writer.views.caret_controller import DocPos

DOCS = Path(__file__).parents[1] / "docs/word/craft"
COMPLEX = "openxml-sdk__2a0c3f69d48f__complex tables.docx"
FLOATING = "libreoffice__02220d7bc652__floattable-overlap-cell.docx"


@pytest.fixture
def show(qtbot: Any) -> Iterator[Any]:
    """Show a canvas between two other fields, which Tab must not move to."""
    hosts = []  # keeps the windows alive for the test

    def _show(doc: Document) -> WriterCanvasView:
        host = QWidget()
        hosts.append(host)
        layout = QVBoxLayout(host)
        canvas = WriterCanvasView(doc)
        layout.addWidget(QLineEdit())
        layout.addWidget(canvas)
        layout.addWidget(QLineEdit())
        qtbot.addWidget(host)
        host.resize(900, 700)
        host.show()
        canvas.setFocus()
        return canvas

    yield _show
    hosts.clear()


def _cells(table: Table) -> list[Cell]:
    return [c for row in table.rows for c in row.cells if c.tc_pr.v_merge != "continue"]


def _first(cell: Cell) -> Paragraph:
    return next(b for b in cell.blocks if isinstance(b, Paragraph))


def _text(cell: Cell) -> str:
    return "".join(r.text for r in _first(cell).runs if isinstance(r, TextItem))


def _table(rows: int, cols: int) -> Table:
    return Table(
        rows=[
            Row(cells=[Cell(blocks=[Paragraph(runs=[TextItem(f"{r}{c}")])]) for c in range(cols)])
            for r in range(rows)
        ]
    )


@pytest.mark.parametrize("name", [COMPLEX, FLOATING])
def test_tab_types_into_the_next_cell_of_every_table(show: Any, name: str) -> None:
    doc = read_docx(DOCS / name)
    canvas = show(doc)
    tables = [entry["tbl"] for entry in list(doc._tbls.values())]
    assert tables
    walked = 0
    for table in tables:
        cells = _cells(table)
        if len(cells) < 2:
            continue
        canvas.controller.set_pos(DocPos(_first(cells[0]).id, 0))
        for cell in cells[1:]:
            QTest.keyClick(canvas, Qt.Key.Key_Tab)
            assert canvas.controller.pos == DocPos(_first(cell).id, 0)
            walked += 1
        QTest.keyClick(canvas, Qt.Key.Key_Backtab, Qt.KeyboardModifier.ShiftModifier)
        assert canvas.controller.pos.para_id == _first(cells[-2]).id
    assert walked
    assert canvas.hasFocus() or canvas.window().focusWidget() is canvas


def test_typing_after_tab_lands_in_the_next_cell(show: Any) -> None:
    doc = Document()
    table = _table(2, 2)
    doc.main.blocks = [table, Paragraph()]
    reindex(doc)
    canvas = show(doc)
    canvas.controller.set_pos(DocPos(_first(table.rows[0].cells[0]).id, 0))
    QTest.keyClicks(canvas, "Test")
    QTest.keyClick(canvas, Qt.Key.Key_Tab)
    QTest.keyClicks(canvas, "Next")
    assert [_text(c) for c in _cells(table)] == ["Test00", "Next01", "10", "11"]


def test_tab_in_the_last_cell_adds_a_row_and_keeps_the_focus(show: Any) -> None:
    doc = Document()
    table = _table(1, 2)
    doc.main.blocks = [table, Paragraph()]
    reindex(doc)
    canvas = show(doc)
    canvas.controller.set_pos(DocPos(_first(table.rows[0].cells[1]).id, 0))
    QTest.keyClick(canvas, Qt.Key.Key_Tab)
    table = canvas.doc.main.blocks[0]
    assert len(table.rows) == 2
    assert canvas.controller.pos.para_id == _first(table.rows[1].cells[0]).id
    assert canvas.window().focusWidget() is canvas
    canvas.undo()
    assert len(canvas.doc.main.blocks[0].rows) == 1


def test_tab_in_a_nested_table_walks_the_inner_cells(show: Any) -> None:
    doc = Document()
    outer, inner = _table(1, 2), _table(2, 2)
    outer.rows[0].cells[0].blocks.append(inner)
    outer.rows[0].cells[0].blocks.append(Paragraph())
    doc.main.blocks = [outer, Paragraph()]
    reindex(doc)
    canvas = show(doc)
    canvas.controller.set_pos(DocPos(_first(inner.rows[0].cells[0]).id, 0))
    QTest.keyClick(canvas, Qt.Key.Key_Tab)
    assert canvas.controller.pos.para_id == _first(inner.rows[0].cells[1]).id


def test_tab_outside_a_table_still_inserts_a_tab(show: Any) -> None:
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem("ab")])]
    reindex(doc)
    canvas = show(doc)
    canvas.controller.set_pos(DocPos(doc.main.blocks[0].id, 1))
    QTest.keyClick(canvas, Qt.Key.Key_Tab)
    assert canvas.controller.pos.offset == 2
    assert canvas.window().focusWidget() is canvas
