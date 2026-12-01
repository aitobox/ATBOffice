# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Caret-vs-paint invariants across screen DPIs and typography (#474).

The offscreen platform always reports 96 DPI, which hid the macOS (72 DPI) font scaling
bug. These tests paint onto a QImage whose DPI is 72, 96 or 144 and make the canvas
measure fonts against that image, so each run is a faithful model of such a screen.

Invariants checked for every painted glyph:
* ``|caret_x - painted_glyph_end_x| <= 1 px``
* ``canvas_to_pos(pos_to_canvas(offset)) == offset``
* painted text spans the width layout reserved for it (no 75% shrink at 72 DPI)
"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QFontMetricsF, QImage, QInputMethodEvent, QPainter

from atboffice.modules.writer.layout.portions import LayoutLine, PortionType
from atboffice.modules.writer.layout.table_layout import iter_table_paragraphs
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

DPIS = [72.0, 96.0, 144.0]
LATIN = "Typing quickly should keep the caret glued to the glyphs on every screen. " * 2
CJK = "输入法提交后光标必须紧贴最后一个字符，不能向左或向右跳动。" * 2
MIXED = "混合排版 Mixed text 与 English words 交替出现，caret 位置必须准确。" * 2


def _image(dpi: float) -> QImage:
    img = QImage(16, 16, QImage.Format.Format_ARGB32)
    dpm = round(dpi / 0.0254)
    img.setDotsPerMeterX(dpm)
    img.setDotsPerMeterY(dpm)
    return img


def _canvas(qtbot, monkeypatch, blocks: list, dpi: float) -> tuple[WriterCanvasView, QImage]:
    doc = Document()
    doc.main.blocks = blocks
    reindex(doc)
    cv = WriterCanvasView(doc=doc)
    qtbot.addWidget(cv)
    cv.resize(900, 700)
    img = _image(dpi)
    assert float(img.logicalDpiY()) == pytest.approx(dpi, abs=0.5)
    monkeypatch.setattr(cv, "_screen_paint_device", lambda: img)
    cv._font_metrics_cache = {}
    return cv, img


def _paint(
    cv: WriterCanvasView, img: QImage, monkeypatch
) -> list[tuple[str, float, QFontMetricsF]]:
    drawn: list[tuple[str, float, QFontMetricsF]] = []
    orig = QPainter.drawText

    def spy(self_painter: QPainter, *args: object) -> None:
        if len(args) == 2 and isinstance(args[0], QPointF) and isinstance(args[1], str):
            fm = QFontMetricsF(self_painter.font(), self_painter.device())
            drawn.append((args[1], args[0].x(), fm))
        return orig(self_painter, *args)

    page = cv.pagination.pages[0]
    painter = QPainter(img)
    monkeypatch.setattr(QPainter, "drawText", spy)
    try:
        rect = QRectF(0.0, 0.0, cv.pt_to_px(page.width), cv.pt_to_px(page.height))
        cv._paint_page_content(painter, rect, page)
    finally:
        monkeypatch.setattr(QPainter, "drawText", orig)
        painter.end()
    return drawn


def _lines_of(cv: WriterCanvasView, para_id: int) -> list[LayoutLine]:
    lines: list[LayoutLine] = []
    for page in cv.pagination.pages:
        for col in (c for reg in page.regions for c in reg.columns):
            for frag in col.fragments:
                if getattr(frag, "paragraph", None) is not None and frag.paragraph.id == para_id:
                    lines.extend(frag.lines)
                tl = getattr(frag, "table_layout", None)
                if tl is not None:
                    for para, pl, _top, _x in iter_table_paragraphs(tl, 0.0, 0.0):
                        if para.id == para_id:
                            lines.extend(pl.lines)
    return lines


def check_parity(cv: WriterCanvasView, img: QImage, monkeypatch, para_id: int) -> int:
    """Assert the caret invariants for every painted glyph of ``para_id``; return checks."""
    drawn = _paint(cv, img, monkeypatch)
    portions = [
        po
        for line in _lines_of(cv, para_id)
        for po in line.portions
        if po.type == PortionType.TEXT and po.text
    ]
    texts = [d for d in drawn if any(d[0] == po.text for po in portions)][: len(portions)]
    assert len(texts) == len(portions)
    checked = 0
    for po, (text, x_px, fm) in zip(portions, texts, strict=True):
        assert text == po.text
        for sub in range(1, len(text) + 1):
            off = po.char_offset + sub
            page_idx, pt, h = cv.controller.pos_to_canvas(DocPos(para_id, off))
            glyph_end = x_px + fm.horizontalAdvance(text[:sub])
            assert abs(cv.pt_to_px(pt.x()) - glyph_end) <= 1.0, (text, sub)
            hit = cv.controller.canvas_to_pos(page_idx, QPointF(pt.x(), pt.y() + h / 2.0))
            assert hit == DocPos(para_id, off), (text, sub)
            checked += 1
    return checked


def _assert_paint_fills_layout(cv: WriterCanvasView, img: QImage, monkeypatch, para_id: int):
    """Painted glyph run of a left-aligned line spans the width layout gave it."""
    drawn = _paint(cv, img, monkeypatch)
    line = _lines_of(cv, para_id)[0]
    text_pos = [po for po in line.portions if po.type == PortionType.TEXT and po.text]
    layout_px = sum(cv.pt_to_px(po.width) for po in text_pos)
    painted_px = sum(fm.horizontalAdvance(t) for t, _x, fm in drawn[: len(text_pos)])
    assert painted_px == pytest.approx(layout_px, rel=0.03)


# ------------------------------------------------------------------ DPI scaling
@pytest.mark.parametrize("dpi", DPIS)
def test_painted_text_fills_layout_width_at_any_dpi(qtbot, monkeypatch, dpi: float) -> None:
    para = Paragraph(runs=[TextItem("Arial glyphs at the right size", RunProperties(font="Arial"))])
    cv, img = _canvas(qtbot, monkeypatch, [para], dpi)
    _assert_paint_fills_layout(cv, img, monkeypatch, para.id)


# --------------------------------------------------------------- typography grid
@pytest.mark.parametrize("dpi", DPIS)
@pytest.mark.parametrize(
    ("text", "font", "jc"),
    [
        (LATIN, "Times New Roman", "left"),
        (LATIN, "Arial", "center"),
        (LATIN, "Arial", "right"),
        (LATIN, "Times New Roman", "both"),
        (CJK, "SimSun", "left"),
        (CJK, "SimSun", "both"),
        (MIXED, "SimSun", "left"),
        (MIXED, "Arial", "both"),
    ],
)
def test_caret_matches_paint(qtbot, monkeypatch, dpi: float, text: str, font: str, jc: str):
    para = Paragraph(
        runs=[TextItem(text, RunProperties(font=font, font_ea="SimSun"))],
        p_pr=ParagraphProperties(jc=jc),
    )
    cv, img = _canvas(qtbot, monkeypatch, [para], dpi)
    assert check_parity(cv, img, monkeypatch, para.id) > 40


@pytest.mark.parametrize("dpi", DPIS)
def test_bold_italic_runs(qtbot, monkeypatch, dpi: float) -> None:
    para = Paragraph(
        runs=[
            TextItem("Bold ", RunProperties(b=True)),
            TextItem("italic ", RunProperties(i=True)),
            TextItem("Arial bold italic ", RunProperties(b=True, i=True, font="Arial")),
            TextItem("粗体中文", RunProperties(b=True)),
        ]
    )
    cv, img = _canvas(qtbot, monkeypatch, [para], dpi)
    assert check_parity(cv, img, monkeypatch, para.id) >= 25


@pytest.mark.parametrize("dpi", DPIS)
def test_custom_tabs(qtbot, monkeypatch, dpi: float) -> None:
    para = Paragraph(
        runs=[TextItem("Item"), TabItem(), TextItem("1,234.50"), TabItem(), TextItem("ok")],
        p_pr=ParagraphProperties(
            tabs=[TabStop(pos=220.0, align="right"), TabStop(pos=320.0, align="center")]
        ),
    )
    cv, img = _canvas(qtbot, monkeypatch, [para], dpi)
    assert check_parity(cv, img, monkeypatch, para.id) >= 14


@pytest.mark.parametrize("dpi", DPIS)
def test_table_cells(qtbot, monkeypatch, dpi: float) -> None:
    cell_para = Paragraph(
        runs=[TextItem("表格单元格 cell text")], p_pr=ParagraphProperties(jc="center")
    )
    table = Table(grid=[220.0, 220.0], rows=[Row(cells=[Cell(blocks=[cell_para]), Cell()])])
    cv, img = _canvas(qtbot, monkeypatch, [table, Paragraph()], dpi)
    assert check_parity(cv, img, monkeypatch, cell_para.id) >= 12


@pytest.mark.parametrize("dpi", DPIS)
def test_rtl_bidi_round_trip(qtbot, monkeypatch, dpi: float) -> None:
    text = "שלום עולם יפה"
    para = Paragraph(runs=[TextItem(text)], p_pr=ParagraphProperties(bidi=True, jc="right"))
    cv, _img = _canvas(qtbot, monkeypatch, [para], dpi)
    if not _lines_of(cv, para.id)[0].is_rtl:
        pytest.skip("layout did not mark the line RTL")
    xs = []
    for off in range(len(text) + 1):
        page_idx, pt, h = cv.controller.pos_to_canvas(DocPos(para.id, off))
        xs.append(pt.x())
        assert cv.controller.canvas_to_pos(page_idx, QPointF(pt.x(), pt.y() + h / 2)).offset == off
    assert xs == sorted(xs, reverse=True)


# ------------------------------------------------------------------- IME commit
@pytest.mark.parametrize("dpi", DPIS)
@pytest.mark.parametrize(
    ("existing", "r_pr", "commit"),
    [
        ("你好", RunProperties(font_ea="SimSun", sz=10.5), "中文输入"),
        ("Hello", RunProperties(font="Arial", sz=14.0), "world"),
        ("Start", RunProperties(sz=12.0), "typing"),
    ],
)
def test_ime_commit_does_not_jump(
    qtbot, monkeypatch, dpi: float, existing: str, r_pr: RunProperties, commit: str
) -> None:
    para = Paragraph(runs=[TextItem(existing, r_pr)])
    cv, _img = _canvas(qtbot, monkeypatch, [para], dpi)
    cv.show()
    cv.controller.set_caret(para.id, len(existing))

    before = cv._caret_viewport_rect().x()
    cv.inputMethodEvent(QInputMethodEvent(commit, []))
    preedit_end = cv._caret_viewport_rect().x()
    assert preedit_end > before

    ev = QInputMethodEvent()
    ev.setCommitString(commit)
    cv.inputMethodEvent(ev)
    assert cv._ime_preedit == ""
    committed = cv._caret_viewport_rect().x()
    # The caret stays where the preedit ended: no leftward (or rightward) jump.
    assert abs(committed - preedit_end) <= 1.0
