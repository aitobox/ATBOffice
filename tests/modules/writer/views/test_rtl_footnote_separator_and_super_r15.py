# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Right-to-left footnotes: the rule on the right, and marks that stay raised (#1199)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.models.document import (
    Document,
    NoteRefItem,
    Paragraph,
    Story,
    TextItem,
    reindex,
)
from atboffice.modules.writer.models.properties import RunProperties
from atboffice.modules.writer.views.canvas_view import WriterCanvasView

FIXTURE = (
    Path(__file__).parents[3]
    / "docs/word/craft/libreoffice__230b901b3be2__tdf118361_RTLfootnoteSeparator.docx"
)


def _view(qtbot: Any, doc: Document) -> WriterCanvasView:
    view = WriterCanvasView(doc)
    qtbot.addWidget(view)
    return view


def _rule(view: WriterCanvasView, monkeypatch: pytest.MonkeyPatch) -> tuple[float, float]:
    """The two ends of the footnote rule, in points from the left of the page."""
    page = view.pagination.pages[0]
    drawn: list[tuple[float, float]] = []
    image = QImage(10, 10, QImage.Format.Format_ARGB32)
    painter = QPainter(image)
    with monkeypatch.context() as patch:
        patch.setattr(QPainter, "drawLine", lambda _self, a, b: drawn.append((a.x(), b.x())))
        rect = QRectF(0, 0, view.pt_to_px(page.width), view.pt_to_px(page.height))
        view._paint_footnote_area(painter, rect, page, page.footnote_area)
    painter.end()
    return drawn[0][0] / view.pt_to_px(1.0), drawn[0][1] / view.pt_to_px(1.0)


def _ink(
    view: WriterCanvasView, line: Any, left: float, right: float
) -> tuple[int, int, set[tuple[int, int, int]]]:
    """Top and bottom row of what ``line`` paints between two x, baseline at 100."""
    image = QImage(1200, 160, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.white)
    painter = QPainter(image)
    base = line.baseline - line.top
    top = 100 / view.pt_to_px(1.0) - base
    view._paint_line_portions(painter, QRectF(0, 0, 1200, 160), line, 20.0, top, False)
    painter.end()
    x0 = view.pt_to_px(20.0)
    rows, colours = [], set()
    for y in range(160):
        for x in range(int(x0 + left), int(x0 + right) + 1):
            c = QColor(image.pixel(x, y))
            if c.lightness() < 140:
                rows.append(y)
                colours.add((c.red() // 128, c.green() // 128, c.blue() // 128))
    return min(rows), max(rows), colours


def test_the_rule_is_over_the_start_of_the_notes(
    qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    view = _view(qtbot, read_docx(FIXTURE))
    page = view.pagination.pages[0]
    right = page.body_left + page.body_width
    assert _rule(view, monkeypatch) == pytest.approx((right - 144.0, right), abs=0.05)

    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem("Text"), NoteRefItem(kind="fn", note_id="1")])]
    doc.fn["1"] = Story(blocks=[Paragraph(runs=[TextItem(" note")])])
    reindex(doc)
    view = _view(qtbot, doc)
    left = view.pagination.pages[0].body_left
    assert _rule(view, monkeypatch) == pytest.approx((left, left + 144.0), abs=0.05)


def test_the_mark_beside_arabic_text_is_small_and_raised(qtbot: Any) -> None:
    view = _view(qtbot, read_docx(FIXTURE))
    page = view.pagination.pages[0]
    body = page.regions[0].columns[0].fragments[0].lines[0]
    note = page.footnote_area.fragments[0].lines[0]
    for line in (body, note):
        geom = view._line_geometry(line)
        assert geom.mode == "rtl"
        slot = next(s for s in geom.slots if isinstance(s.portion.data, NoteRefItem))
        mark = slot.portion
        _font, metrics, _colour = view._get_portion_font_and_metrics(mark)
        # As wide as a digit of its own small font
        width = metrics.horizontalAdvance("1")
        top, bottom, _colours = _ink(view, line, slot.x, slot.x + width - 1)
        assert bottom == pytest.approx(100 - view.pt_to_px(mark.baseline_shift), abs=2.0)
        assert bottom - top < metrics.ascent()


def test_each_run_keeps_its_look(qtbot: Any) -> None:
    doc = Document()
    runs = [
        TextItem("שלום ", r_pr=RunProperties(rtl=True, color="#FF0000")),
        TextItem("עולם", r_pr=RunProperties(rtl=True, color="#0000FF")),
        TextItem("אב", r_pr=RunProperties(rtl=True, vert="subscript")),
    ]
    para = Paragraph(runs=runs)
    para.p_pr.bidi = True
    doc.main.blocks = [para]
    reindex(doc)
    view = _view(qtbot, doc)
    line = view.pagination.pages[0].regions[0].columns[0].fragments[0].lines[0]
    slots = {s.portion.text: s for s in view._line_geometry(line).slots}
    red, blue, low = (
        _ink(view, line, slots[t].x + 1, slots[t].x + slots[t].advance - 1)
        for t in ("שלום", "עולם", "אב")
    )
    assert red[2] == {(1, 0, 0)} and blue[2] == {(0, 0, 1)}
    assert low[1] > blue[1]


def test_a_line_in_one_look_has_no_formats(qtbot: Any) -> None:
    doc = Document()
    para = Paragraph(runs=[TextItem("שלום עולם", r_pr=RunProperties(rtl=True))])
    para.p_pr.bidi = True
    doc.main.blocks = [para]
    reindex(doc)
    view = _view(qtbot, doc)
    line = view.pagination.pages[0].regions[0].columns[0].fragments[0].lines[0]
    rtl: Any = view._line_geometry(line).rtl_line
    assert rtl._layout.formats() == []
