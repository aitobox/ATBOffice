# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Borders of several parallel lines, measured against Word 2010 (#1137)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QPointF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.drawing.compound_border import border_width, compound_widths, device_bands
from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.layout.table_layout import layout_table
from atboffice.modules.writer.models.document import Document, Paragraph, Table, TextItem, reindex
from atboffice.modules.writer.models.properties import BorderProperties
from atboffice.modules.writer.models.table import create_simple_table
from atboffice.modules.writer.views.canvas_view import WriterCanvasView
from atboffice.modules.writer.views.compound_borders import paint_compound_border

CRAFT = Path(__file__).parents[3] / "docs/word/craft"
ACROSS = CRAFT / "libreoffice__05e41b4a7948__double-border-horizontal.docx"
DOWN = CRAFT / "libreoffice__74e9e07e28e4__double-border-vertical.docx"
SIDES = ("top", "left", "bottom", "right")


def _border(val: str, sz: float = 6.0, **more: Any) -> BorderProperties:
    return BorderProperties(val=val, sz=sz, color="000000", **more)


def _runs(dark: list[bool]) -> list[tuple[bool, int]]:
    """Lengths of the dark and light stretches, without the light ones at both ends."""
    out: list[tuple[bool, int]] = []
    for value in dark:
        if out and out[-1][0] == value:
            out[-1] = (value, out[-1][1] + 1)
        else:
            out.append((value, 1))
    return out[not out[0][0] : len(out) - (not out[-1][0])]


class _Page:
    """The first page of a document as the canvas paints it."""

    def __init__(self, qtbot: Any, doc: Document, zoom: float = 2.0) -> None:
        self.view = view = WriterCanvasView(doc)
        qtbot.addWidget(view)
        view.resize(1500, 700)
        view.set_zoom(zoom)
        view.show()
        self.image = view.viewport().grab().toImage()
        self.page = view.pagination.pages[0]
        self.column = self.page.regions[0].columns[0]
        scroll = QPointF(view.horizontalScrollBar().value(), view.verticalScrollBar().value())
        self.corner = view.page_rect_canvas(0).topLeft() - scroll

    def table(self) -> tuple[float, float, Any]:
        frag = next(f for f in self.column.fragments if f.table_layout)
        tl = frag.table_layout
        x = self.page.body_left + self.column.left + tl.x
        return x, self.page.body_top + self.column.top + frag.top, tl

    def scan(self, x: float, y: float, dx: float, dy: float) -> list[tuple[bool, int]]:
        """Dark and light stretches from a point (points) on, over a distance (points)."""
        view = self.view
        steps = round(view.pt_to_px(dx + dy))
        px, py = self.corner.x() + view.pt_to_px(x), self.corner.y() + view.pt_to_px(y)
        across = dx > 0
        return _runs(
            [
                self.image.pixelColor(
                    int(px + (i if across else 0)), int(py + (0 if across else i))
                ).lightness()
                < 128
                for i in range(steps)
            ]
        )


def _near(found: list[tuple[bool, int]], widths: list[int]) -> bool:
    return len(found) == len(widths) and all(
        abs(size - width) <= 1 for (_dark, size), width in zip(found, widths, strict=True)
    )


def test_horizontal_borders_of_the_file(qtbot: Any) -> None:
    page = _Page(qtbot, read_docx(ACROSS))
    x, y, tl = page.table()
    # 3, 3 and 6 points at 2.67 pixels each: thin, gap, thick, as in Word.
    assert _near(page.scan(x + 200, y - 9, 0, 18), [8, 8, 16])
    assert _near(page.scan(x + 200, y + tl.height - 9, 0, 18), [16, 8, 8])


def test_vertical_borders_of_the_file(qtbot: Any) -> None:
    page = _Page(qtbot, read_docx(DOWN))
    x, y, tl = page.table()
    assert _near(page.scan(x - 9, y + tl.height / 2, 18, 0), [16, 8, 8])
    assert _near(page.scan(x + tl.width - 9, y + tl.height / 2, 18, 0), [8, 8, 16])


def test_the_text_keeps_clear_of_thick_borders() -> None:
    def room(val: str, sz: float) -> tuple[float, float]:
        doc = Document()
        table = create_simple_table(1, 1, col_widths=[80.0])
        cell = table.rows[0].cells[0]
        cell.tc_pr.borders = {side: _border(val, sz) for side in SIDES}
        doc.main.blocks = [table, Paragraph()]
        reindex(doc)
        tl = layout_table(table, 468.0, doc)
        return tl.rows[0].cells[0].content_height, tl.rows[0].cells[0].mar_t

    plain = room("single", 6.0)
    assert room("thickThinMediumGap", 6.0) == pytest.approx((plain[0] + 8.0, plain[1] + 4.0))
    assert room("double", 0.5) == room("single", 0.5)
    assert room("double", 1.25) == room("single", 1.25)


@pytest.mark.parametrize(
    ("val", "widths"),
    [
        ("double", (6, 6, 6)),
        ("triple", (6, 6, 6, 6, 6)),
        ("thickThinSmallGap", (0.75, 0.75, 6)),
        ("thinThickSmallGap", (6, 0.75, 0.75)),
        ("thickThinMediumGap", (3, 3, 6)),
        ("thinThickMediumGap", (6, 3, 3)),
        ("thickThinLargeGap", (0.75, 6, 1.5)),
        ("thinThickLargeGap", (1.5, 6, 0.75)),
        ("thinThickThinSmallGap", (0.75, 0.75, 6, 0.75, 0.75)),
        ("thinThickThinMediumGap", (3, 3, 6, 3, 3)),
        ("thinThickThinLargeGap", (0.75, 6, 1.5, 6, 0.75)),
    ],
)
def test_widths_of_the_lines(val: str, widths: tuple[float, ...]) -> None:
    assert compound_widths(_border(val)) == widths
    assert border_width(_border(val)) == sum(widths)


@pytest.mark.parametrize("val", ["single", "dashed", "dotted", "thick", "none", "nil", "wave"])
def test_other_borders_are_left_to_the_pen(qapp: Any, val: str) -> None:
    image = QImage(20, 20, QImage.Format.Format_ARGB32)
    painter = QPainter(image)
    border = _border(val)
    assert compound_widths(border) == () and border_width(border) == 6.0
    assert not paint_compound_border(painter, border, QColor("black"), "top", 10, 0, 20, 1.0)
    painter.end()


def test_every_line_and_gap_is_seen_when_small() -> None:
    bands = device_bands(compound_widths(_border("double", 0.5)), 0.7)
    assert [high - low for low, high in bands] == [1.0, 1.0]
    assert bands[1][0] - bands[0][1] == 1.0


def test_corners_of_a_double_box_are_closed(qapp: Any) -> None:
    image = QImage(60, 60, QImage.Format.Format_ARGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    border = _border("double", 2.0)
    for side, at in (("top", 15), ("left", 15), ("bottom", 45), ("right", 45)):
        assert paint_compound_border(
            painter, border, QColor("black"), side, at, 15, 45, 1.0, (border, border)
        )
    painter.end()

    def dark(x: int, y: int) -> bool:
        return image.pixelColor(x, y).lightness() < 128

    outer, gap, inner, inside = 12, 14, 16, 18
    far = [59 - v for v in (outer, gap, inner)]
    for x in (outer, far[0]):
        assert all(dark(x, y) for y in range(outer, far[0] + 1))
        assert all(dark(y, x) for y in range(outer, far[0] + 1))
    for x in (gap, far[1]):
        assert not any(dark(x, y) for y in range(gap, far[1] + 1))
        assert not any(dark(y, x) for y in range(gap, far[1] + 1))
    assert all(dark(inner, y) and dark(y, inner) for y in range(inner, far[2] + 1))
    assert not any(dark(x, y) for x in range(inside, 40) for y in range(inside, 40))


def test_paragraph_borders_lie_outside_the_text(qtbot: Any) -> None:
    doc = Document()
    para = Paragraph(runs=[TextItem("x")])
    para.p_pr.borders = {side: _border("thinThickMediumGap", 4.0, space=2.0) for side in SIDES}
    doc.main.blocks = [Paragraph(), Paragraph(), para, Paragraph()]
    reindex(doc)
    page = _Page(qtbot, doc)
    frag = page.column.fragments[2]
    x = page.page.body_left + page.column.left
    y = page.page.body_top + page.column.top + frag.top + frag.height / 2
    # Eight points of lines (thick, gap, thin) that end two points before the text.
    assert _near(page.scan(x - 14, y, 13, 0), [11, 5, 5])
    dark = page.scan(x - 14, y, 12.5, 0)
    assert sum(size for _d, size in dark) == pytest.approx(page.view.pt_to_px(8.0), abs=1.5)


def test_page_borders_have_all_their_lines(qtbot: Any) -> None:
    doc = Document()
    doc.main.blocks = [Paragraph()]
    doc.sect.pg_borders = {side: _border("triple", 2.0, space=4.0) for side in SIDES}
    reindex(doc)
    page = _Page(qtbot, doc)
    left, top = page.page.body_left, page.page.body_top
    assert _near(page.scan(left - 18, top + 60, 17, 0), [5] * 5)
    assert _near(page.scan(left + 60, top - 18, 0, 17), [5] * 5)


def test_a_table_with_borders_of_its_own_in_each_cell(qtbot: Any) -> None:
    doc = Document()
    table = create_simple_table(2, 2, col_widths=[80.0, 80.0])
    for row in table.rows:
        for cell in row.cells:
            cell.tc_pr.borders = {side: _border("double", 1.5) for side in SIDES}
    doc.main.blocks = [table, Paragraph()]
    reindex(doc)
    page = _Page(qtbot, doc)
    x, y, tl = page.table()
    assert isinstance(table, Table)
    middle = y + tl.rows[1].y
    assert _near(page.scan(x + 40, middle - 5, 0, 10), [4, 4, 4])
    assert _near(page.scan(x + 75, y + 9, 10, 0), [4, 4, 4])
