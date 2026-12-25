# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Character borders and table cell fills are painted without gaps or seams (#928)."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QImage, QPainter

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.models.document import Document, Paragraph, Table, TextItem
from atboffice.modules.writer.models.properties import (
    BorderProperties,
    ParagraphProperties,
    RunProperties,
    ShadingProperties,
)
from atboffice.modules.writer.models.table import create_simple_table
from atboffice.modules.writer.views.canvas_view import WriterCanvasView

COMPLEX = (
    Path(__file__).parents[3] / "docs/word/craft/openxml-sdk__2a0c3f69d48f__complex tables.docx"
)
BOX = BorderProperties(val="single", sz=0.5, color="auto")
GREY = ShadingProperties(val="clear", fill="C0C0C0")


def _run(text: str, **props: object) -> TextItem:
    return TextItem(text=text, r_pr=RunProperties(**props))


def _canvas(qtbot, blocks: list) -> WriterCanvasView:
    view = WriterCanvasView()
    qtbot.addWidget(view)
    view.resize(900, 700)
    doc = Document()
    doc.main.blocks = blocks
    view.set_document(doc)
    return view


def _fragments(view: WriterCanvasView) -> list:
    return [
        f
        for page in view.pagination.pages
        for region in page.regions
        for column in region.columns
        for f in column.fragments
    ]


def _boxes(view: WriterCanvasView, monkeypatch) -> list[QRectF]:
    drawn: list[QRectF] = []
    real = WriterCanvasView._paint_run_border

    def spy(self, painter, po, rect) -> None:
        drawn.append(QRectF(rect))
        real(self, painter, po, rect)

    monkeypatch.setattr(WriterCanvasView, "_paint_run_border", spy)
    image = QImage(900, 700, QImage.Format.Format_RGB32)
    view.render(image)
    return drawn


@pytest.mark.parametrize("jc", ["left", "both"])
def test_char_border_is_one_box_around_same_border_runs(qtbot, monkeypatch, jc: str) -> None:
    para = Paragraph(
        p_pr=ParagraphProperties(jc=jc),
        runs=[
            _run("前"),
            _run("帝景", bdr=BOX, shd=GREY),
            _run("湖畔", bdr=BOX, shd=GREY, b=True),
            _run("文字" * 60),
        ],
    )
    (box,) = _boxes(_canvas(qtbot, [para]), monkeypatch)
    assert box.width() > 2 * box.height() > 0


def test_char_borders_that_differ_get_a_box_each(qtbot, monkeypatch) -> None:
    red = BorderProperties(val="single", sz=0.5, color="FF0000")
    runs = [_run("one", bdr=BOX), _run("two", bdr=red), _run(" gap "), _run("three", bdr=red)]
    assert len(_boxes(_canvas(qtbot, [Paragraph(runs=runs)]), monkeypatch)) == 3


@pytest.mark.parametrize("jc", ["left", "both"])
def test_shading_leaves_the_char_border_closed(qtbot, jc: str) -> None:
    text = [_run("帝景湖畔", bdr=BOX, shd=GREY, spacing=2.3, color="C0C0C0"), _run("文字" * 60)]
    view = _canvas(qtbot, [Paragraph(p_pr=ParagraphProperties(jc=jc), runs=text)])
    boxes: list[QRectF] = []
    with pytest.MonkeyPatch.context() as patch:
        boxes = _boxes(view, patch)
    image = QImage(900, 700, QImage.Format.Format_RGB32)
    offset = view.viewport().mapTo(view, view.viewport().rect().topLeft())
    view.render(image)
    (box,) = boxes
    left, right = int(box.left()) + offset.x(), int(box.right()) + offset.x()
    top, bottom = int(box.top()) + offset.y(), int(box.bottom()) + offset.y()
    for y in (top, bottom):
        # Half a point is a dark grey line (#1022), unbroken on the light grey shading.
        assert max(image.pixelColor(x, y).red() for x in range(left + 1, right)) < 0x60
    # Grey text on grey: the inside is one even band, without lines between the characters.
    inside = {image.pixelColor(x, top + 2).name() for x in range(left + 1, right)}
    assert inside == {"#c0c0c0"}


@pytest.mark.parametrize("text", ["plain", "纯文本"])
def test_a_run_with_only_a_char_border_gets_its_box(qtbot, monkeypatch, text: str) -> None:
    view = _canvas(qtbot, [Paragraph(runs=[_run(text)])])
    assert _boxes(view, monkeypatch) == []
    view.doc.main.blocks[0].runs[0].r_pr.bdr = BOX
    view.set_document(view.doc)
    assert len(_boxes(view, monkeypatch)) == 1


def test_char_border_does_not_change_the_layout(qtbot) -> None:
    def lines(bdr: BorderProperties | None) -> list[tuple[float, float, int]]:
        view = _canvas(qtbot, [Paragraph(runs=[_run("帝景湖畔 word " * 30, bdr=bdr)])])
        return [(ln.top, ln.height, len(ln.portions)) for ln in _fragments(view)[0].lines]

    assert lines(BOX) == lines(None)


def test_bdr_round_trips(tmp_path) -> None:
    doc = Document()
    border = BorderProperties(val="double", sz=0.75, space=1.0, color="FF0000")
    doc.main.blocks = [Paragraph(runs=[_run("boxed", bdr=border)])]
    path = tmp_path / "bdr.docx"
    path.write_bytes(write_docx(doc))
    (para,) = [b for b in read_docx(path).main.blocks if isinstance(b, Paragraph)]
    bdr = para.runs[0].r_pr.bdr
    assert (bdr.val, bdr.sz, bdr.space, bdr.color.lstrip("#")) == ("double", 0.75, 1.0, "FF0000")


def _table_image(view: WriterCanvasView, scale: float) -> tuple[QImage, QRectF]:
    """The first table of ``view`` painted alone at a fractional origin, and where it is."""
    layout = next(f.table_layout for f in _fragments(view) if f.table_layout is not None)
    view._zoom = scale
    image = QImage(1000, 700, QImage.Format.Format_RGB32)
    image.fill(0xFFFFFFFF)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    view._paint_table_layout(painter, QRectF(0.0, 0.0, 0.0, 0.0), layout, 10.3, 10.3)
    painter.end()
    cells = [c for r in layout.rows for c in r.cells]
    right, bottom = max(c.x + c.width for c in cells), max(c.y + c.height for c in cells)
    return image, QRectF(
        view.pt_to_px(10.3), view.pt_to_px(10.3), view.pt_to_px(right), view.pt_to_px(bottom)
    )


@pytest.mark.parametrize("scale", [1.0, 1.1, 1.37])
def test_vmerge_and_plain_cells_of_one_colour_have_no_seams(qtbot, scale: float) -> None:
    table = create_simple_table(4, 3, 313.7)
    table.tbl_pr.borders = {}
    for r, row in enumerate(table.rows):
        row.tr_pr.h, row.tr_pr.h_rule = 21.3, "exact"
        for cell in row.cells:
            cell.tc_pr.shd, cell.tc_pr.borders = GREY, {}
        row.cells[0].tc_pr.v_merge = "restart" if r in (0, 2) else "continue"
    image, box = _table_image(_canvas(qtbot, [table, Paragraph()]), scale)
    colours = {
        image.pixelColor(x, y).name()
        for x in range(int(box.left()) + 2, int(box.right()) - 1)
        for y in range(int(box.top()) + 2, int(box.bottom()) - 1)
    }
    assert colours == {"#c0c0c0"}


def test_table_paint_keeps_each_cell_colour(qtbot) -> None:
    table = create_simple_table(1, 3, 300.0)
    table.tbl_pr.borders = {}
    fills = ("FF0000", "FF0000", "00FF00")
    for cell, fill in zip(table.rows[0].cells, fills):
        cell.tc_pr.shd, cell.tc_pr.borders = ShadingProperties(val="clear", fill=fill), {}
    image, box = _table_image(_canvas(qtbot, [table, Paragraph()]), 1.0)
    y = int(box.center().y())
    seen = [image.pixelColor(int(box.left() + box.width() * f), y).name() for f in (0.2, 0.5, 0.8)]
    assert seen == [f"#{fill.lower()}" for fill in fills]


def test_complex_tables_label_cells_are_solid(qtbot) -> None:
    doc = read_docx(COMPLEX)
    table = next(b for b in doc.main.blocks if isinstance(b, Table))
    fills = {c.tc_pr.shd.effective_fill() for r in table.rows for c in r.cells[:1]}
    assert len(fills) == 1
    view = WriterCanvasView()
    qtbot.addWidget(view)
    view.set_document(doc)
    image, box = _table_image(view, 1.1)
    # Left of the text of the label column only black borders interrupt the fill, and an
    # edge blends the fill with the border: nothing is ever lighter than the fill.
    grey = image.pixelColor(int(box.left()) + 5, int(box.top()) + 8).red()
    column = [image.pixelColor(int(box.left()) + 5, y).red() for y in range(16, int(box.bottom()))]
    assert max(column) <= grey
