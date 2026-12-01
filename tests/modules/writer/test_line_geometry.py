# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Painting, caret, selection and hit-testing share one line geometry (#472)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QFontMetricsF, QImage, QPainter

from atboffice.modules.writer.layout.portions import LayoutLine, Portion, PortionType
from atboffice.modules.writer.models.document import (
    Cell,
    Document,
    Paragraph,
    Row,
    TabItem,
    Table,
    TextItem,
    reindex,
)
from atboffice.modules.writer.models.properties import ParagraphProperties, RunProperties, TabStop
from atboffice.modules.writer.views.canvas_view import WriterCanvasView
from atboffice.modules.writer.views.caret_controller import DocPos
from atboffice.modules.writer.views.line_geometry import LineVisualGeometry

LATIN = "The quick brown fox jumps over the lazy dog and keeps running far away. " * 3
CJK = "中文排版需要两端对齐，每个汉字之间的间距都会被均匀拉伸以填满整行宽度。" * 3


# --------------------------------------------------------------- pure geometry
def _po(kind: PortionType, text: str, off: int, width: float) -> Portion:
    return Portion(type=kind, text=text, width=width, char_offset=off, length=len(text) or 1)


def _fixed_measure(_po: object, text: str) -> float:
    return 10.0 * len(text)


def test_center_alignment_shifts_every_offset() -> None:
    line = LayoutLine(portions=[_po(PortionType.TEXT, "abcd", 0, 30.0)], width=60.0, jc="center")
    geom = LineVisualGeometry(line, _fixed_measure, 1.0)
    # Painted width 40 in a 60 wide line: 10 units of slack on the left.
    assert geom.offset_to_x(0) == pytest.approx(10.0)
    assert geom.offset_to_x(4) == pytest.approx(50.0)
    assert geom.x_to_offset(31.0) == 2


def test_justified_cjk_gap_is_counted_by_caret_and_hit_test() -> None:
    portions = [_po(PortionType.TEXT, ch, i, 10.0) for i, ch in enumerate("中文字")]
    line = LayoutLine(portions=portions, width=50.0, extra_space_per_cjk_gap=5.0)
    geom = LineVisualGeometry(line, _fixed_measure, 1.0)
    assert geom.mode == "justify_cjk"
    # 30 units of glyphs, 20 of slack over two gaps.
    assert [s.x for s in geom.slots] == pytest.approx([0.0, 20.0, 40.0])
    assert geom.offset_to_x(1) == pytest.approx(10.0)  # end of the first glyph
    assert geom.offset_to_x(2) == pytest.approx(30.0)
    for off in range(4):
        assert geom.x_to_offset(geom.offset_to_x(off)) == off


def test_right_tab_stop_advance_matches_painting() -> None:
    tab = Portion(
        type=PortionType.TAB,
        width=5.0,
        char_offset=1,
        length=1,
        data=SimpleNamespace(pos=100.0, align="right"),
    )
    line = LayoutLine(
        portions=[_po(PortionType.TEXT, "a", 0, 10.0), tab, _po(PortionType.TEXT, "bc", 2, 20.0)]
    )
    geom = LineVisualGeometry(line, _fixed_measure, 1.0)
    assert geom.offset_to_x(4) == pytest.approx(100.0)


# ----------------------------------------------------------- canvas parity
def _canvas(qtbot, blocks: list) -> WriterCanvasView:
    doc = Document()
    doc.main.blocks = blocks
    reindex(doc)
    cv = WriterCanvasView(doc=doc)
    qtbot.addWidget(cv)
    cv.resize(900, 700)
    return cv


def _paint_spy(cv: WriterCanvasView, monkeypatch) -> list[tuple[str, float, QFontMetricsF]]:
    drawn: list[tuple[str, float, QFontMetricsF]] = []
    orig = QPainter.drawText

    def spy(self_painter: QPainter, *args: object) -> None:
        if len(args) == 2 and isinstance(args[0], QPointF) and isinstance(args[1], str):
            drawn.append((args[1], args[0].x(), QFontMetricsF(self_painter.font())))
        return orig(self_painter, *args)

    page = cv.pagination.pages[0]
    img = QImage(10, 10, QImage.Format.Format_ARGB32)
    painter = QPainter(img)
    monkeypatch.setattr(QPainter, "drawText", spy)
    try:
        rect = QRectF(0.0, 0.0, cv.pt_to_px(page.width), cv.pt_to_px(page.height))
        cv._paint_page_content(painter, rect, page)
    finally:
        monkeypatch.setattr(QPainter, "drawText", orig)
        painter.end()
    return drawn


def _text_portions(cv: WriterCanvasView, para_id: int) -> list[Portion]:
    out: list[Portion] = []
    for line in _lines_of(cv, para_id):
        out.extend(p for p in line.portions if p.type == PortionType.TEXT and p.text)
    return out


def _lines_of(cv: WriterCanvasView, para_id: int) -> list[LayoutLine]:
    from atboffice.modules.writer.layout.table_layout import iter_table_paragraphs

    lines: list[LayoutLine] = []
    for page in cv.pagination.pages:
        for col in (c for reg in page.regions for c in reg.columns):
            for frag in col.fragments:
                if getattr(frag, "paragraph", None) is not None:
                    if frag.paragraph.id == para_id:
                        lines.extend(frag.lines)
                tl = getattr(frag, "table_layout", None)
                if tl is not None:
                    for para, pl, _top, _x in iter_table_paragraphs(tl, 0.0, 0.0):
                        if para.id == para_id:
                            lines.extend(pl.lines)
    return lines


def assert_caret_matches_paint(cv: WriterCanvasView, monkeypatch, para_id: int) -> int:
    """Every glyph end painted for ``para_id`` is where the caret goes and clicks land."""
    drawn = _paint_spy(cv, monkeypatch)
    portions = _text_portions(cv, para_id)
    texts = [d for d in drawn if any(d[0] == p.text for p in portions)]
    assert len(texts) >= len(portions)
    texts = texts[: len(portions)]
    checked = 0
    for po, (text, x_px, fm) in zip(portions, texts, strict=True):
        assert text == po.text
        for sub in range(1, len(text) + 1):
            off = po.char_offset + sub
            page_idx, pt, h = cv.controller.pos_to_canvas(DocPos(para_id, off))
            glyph_end = x_px + fm.horizontalAdvance(text[:sub])
            assert cv.pt_to_px(pt.x()) == pytest.approx(glyph_end, abs=1.0), (text, sub)
            hit = cv.controller.canvas_to_pos(page_idx, QPointF(pt.x(), pt.y() + h / 2.0))
            assert hit == DocPos(para_id, off), (text, sub)
            checked += 1
    return checked


@pytest.mark.parametrize("jc", ["left", "center", "right", "both"])
def test_latin_alignment_caret_matches_paint(qtbot, monkeypatch, jc: str) -> None:
    para = Paragraph(runs=[TextItem(LATIN)], p_pr=ParagraphProperties(jc=jc))
    cv = _canvas(qtbot, [para])
    assert assert_caret_matches_paint(cv, monkeypatch, para.id) > 50


@pytest.mark.parametrize("jc", ["left", "center", "both"])
def test_cjk_alignment_caret_matches_paint(qtbot, monkeypatch, jc: str) -> None:
    para = Paragraph(runs=[TextItem(CJK)], p_pr=ParagraphProperties(jc=jc))
    cv = _canvas(qtbot, [para])
    assert assert_caret_matches_paint(cv, monkeypatch, para.id) > 50


def test_bold_italic_runs_caret_matches_paint(qtbot, monkeypatch) -> None:
    para = Paragraph(
        runs=[
            TextItem("Bold words ", r_pr=RunProperties(b=True)),
            TextItem("italic words ", r_pr=RunProperties(i=True)),
            TextItem("both kinds", r_pr=RunProperties(b=True, i=True, font="Arial")),
        ]
    )
    cv = _canvas(qtbot, [para])
    assert assert_caret_matches_paint(cv, monkeypatch, para.id) > 20


def test_custom_tab_stops_caret_matches_paint(qtbot, monkeypatch) -> None:
    para = Paragraph(
        runs=[TextItem("Name"), TabItem(), TextItem("12.50"), TabItem(), TextItem("end")],
        p_pr=ParagraphProperties(
            tabs=[TabStop(pos=200.0, align="right"), TabStop(pos=300.0, align="center")]
        ),
    )
    cv = _canvas(qtbot, [para])
    assert assert_caret_matches_paint(cv, monkeypatch, para.id) >= 12


def test_table_cell_caret_matches_paint(qtbot, monkeypatch) -> None:
    cell_para = Paragraph(runs=[TextItem("Cell text in a table")])
    table = Table(grid=[200.0, 200.0], rows=[Row(cells=[Cell(blocks=[cell_para]), Cell()])])
    cv = _canvas(qtbot, [table, Paragraph()])
    assert assert_caret_matches_paint(cv, monkeypatch, cell_para.id) >= 15


def test_rtl_line_round_trips_through_qt_layout(qtbot) -> None:
    para = Paragraph(runs=[TextItem("שלום עולם")], p_pr=ParagraphProperties(bidi=True, jc="right"))
    cv = _canvas(qtbot, [para])
    line = _lines_of(cv, para.id)[0]
    if not line.is_rtl:
        pytest.skip("layout did not mark the line RTL")
    geom = cv._line_geometry(line)
    assert geom.mode == "rtl"
    xs = []
    for off in range(len("שלום עולם") + 1):
        page_idx, pt, h = cv.controller.pos_to_canvas(DocPos(para.id, off))
        xs.append(pt.x())
        hit = cv.controller.canvas_to_pos(page_idx, QPointF(pt.x(), pt.y() + h / 2.0))
        assert hit.offset == off
    # Right-to-left text: the caret moves left as the offset grows.
    assert xs == sorted(xs, reverse=True)


def test_selection_rect_spans_painted_glyphs(qtbot, monkeypatch) -> None:
    para = Paragraph(runs=[TextItem("Centered selection")], p_pr=ParagraphProperties(jc="center"))
    cv = _canvas(qtbot, [para])
    drawn = _paint_spy(cv, monkeypatch)
    text, x_px, fm = next(d for d in drawn if d[0].startswith("Centered"))
    rects: list[QRectF] = []
    monkeypatch.setattr(QPainter, "fillRect", lambda _p, r, _c: rects.append(QRectF(r)))
    img = QImage(10, 10, QImage.Format.Format_ARGB32)
    painter = QPainter(img)
    try:
        page = cv.pagination.pages[0]
        rect = QRectF(0.0, 0.0, cv.pt_to_px(page.width), cv.pt_to_px(page.height))
        col = page.regions[0].columns[0]
        frag = col.fragments[0]
        cv._paint_para_selection_lines(
            painter,
            rect,
            para,
            frag.lines,
            page.body_left + col.left,
            page.body_top + col.top + frag.top,
            para._o,
            para._o,
            0,
            8,
        )
    finally:
        painter.end()
    assert rects
    assert rects[0].left() == pytest.approx(x_px, abs=1.0)
    assert rects[0].right() == pytest.approx(x_px + fm.horizontalAdvance(text[:8]), abs=1.0)
