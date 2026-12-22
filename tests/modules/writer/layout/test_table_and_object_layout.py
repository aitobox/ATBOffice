# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Visual defects of the Word R1 audit: placeholders (#791), balloons, tracked changes,
right-to-left lines and math (#795)."""

from __future__ import annotations

from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.layout.math_layout import (
    RenderPath,
    RenderText,
    _make_bracket_op,
    layout_run,
    layout_sequence,
)
from atboffice.modules.writer.models.drawing import PictureItem
from atboffice.modules.writer.models.omml import MathNary, MathRun, MathSub
from atboffice.modules.writer.views.canvas_view import WriterCanvasView

WORD = Path(__file__).parents[3] / "docs" / "word"
SDSD = WORD / "craft" / "openxml-sdk__8ebf4a8ee5a2__sdsd.docx"
COMMENT035 = WORD / "craft" / "openxml-sdk__15ef959ac3e1__Comment035.docx"
TRACKED = WORD / "craft" / "libreoffice__f4333eb00714__tdf149711.docx"
RTL = WORD / "docx" / "openxml-sdk__Comment066.docx"


@pytest.fixture
def show(qtbot):
    def open_(path: Path) -> WriterCanvasView:
        canvas = WriterCanvasView(read_docx(path))
        qtbot.addWidget(canvas)
        canvas.resize(1200, 900)
        return canvas

    return open_


def _paint(canvas: WriterCanvasView, page_index: int = 0) -> QImage:
    page = canvas.pagination.pages[page_index]
    image = QImage(int(page.width), int(page.height), QImage.Format.Format_ARGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    canvas.render_page_to_painter(painter, page)
    painter.end()
    return image


def _colours(image: QImage) -> set[str]:
    return {
        image.pixelColor(x, y).name() for y in range(image.height()) for x in range(image.width())
    }


def test_empty_pict_elements_draw_no_placeholder(show) -> None:
    canvas = show(SDSD)
    pictures = [
        item
        for block in canvas.doc.main.blocks
        for item in block.runs
        if isinstance(item, PictureItem)
    ]
    assert len(pictures) == 4 and all(p.empty_container for p in pictures)
    image = _paint(canvas)
    fill = QColor("#F4F4F4")  # a placeholder is a filled 72 pt square
    assert (
        sum(
            image.pixelColor(x, y) == fill
            for y in range(image.height())
            for x in range(image.width())
        )
        < 200
    )


def test_comment_balloons_do_not_overlap(show, monkeypatch) -> None:
    canvas = show(COMMENT035)
    drawn: list[Any] = []
    real = QPainter.drawRoundedRect

    def record(self: QPainter, rect: Any, *args: Any) -> None:
        drawn.append(rect)
        real(self, rect, *args)

    monkeypatch.setattr(QPainter, "drawRoundedRect", record)
    canvas.grab()
    gutter = canvas.page_rect_canvas(0).right()
    balloons = sorted(
        (r for r in drawn if hasattr(r, "left") and r.left() >= gutter), key=lambda r: r.top()
    )
    assert len(balloons) >= 20
    assert all(a.bottom() <= b.top() for a, b in pairwise(balloons))


def test_moved_and_changed_text_is_coloured(show) -> None:
    image = _paint(show(TRACKED))
    greens = {
        c for c in _colours(image) if QColor(c).green() > QColor(c).red() + 60 and c != "#ffffff"
    }
    assert greens


def test_right_to_left_lines_keep_their_last_word(show) -> None:
    canvas = show(RTL)
    lines = [
        line
        for reg in canvas.pagination.pages[0].regions
        for col in reg.columns
        for frag in col.fragments
        for line in frag.lines
        if line.is_rtl and line.portions
    ]
    checked = 0
    for line in lines:
        geometry = canvas._line_geometry(line)
        if geometry.mode != "rtl":
            continue
        checked += 1
        text = "".join(po.text for po in geometry.rtl_portions)
        assert geometry.rtl_line._line.textLength() == len(text), text
    assert checked > 10


def _texts(box: Any) -> list[RenderText]:
    return [op for op in box.render_ops if isinstance(op, RenderText)]


def test_math_slants_letters_only(qapp) -> None:
    ops = _texts(layout_run(MathRun(text="2x+10"), 12.0, "Cambria Math"))
    assert [(op.text, op.italic) for op in ops] == [
        ("2", False),
        ("x", True),
        ("+", False),
        ("10", False),
    ]
    upright = _texts(layout_run(MathRun(text="sin", normal=True), 12.0, "Cambria Math"))
    assert [(op.text, op.italic) for op in upright] == [("sin", False)]


def test_letters_after_a_subscript_and_before_a_sum_keep_clear(qapp) -> None:
    sub = MathSub(base=[MathRun(text="β")], sub=[MathRun(text="t")])
    beta, t, x = _texts(layout_sequence([sub, MathRun(text="x")], 12.0, "Cambria Math"))
    alone = layout_sequence([MathRun(text="t")], t.font_size, "Cambria Math").width
    assert x.x > t.x + alone

    nary = MathNary(op="∑", base=[MathRun(text="x")])
    one = layout_run(MathRun(text="1"), 12.0, "Cambria Math").width
    ops = _texts(layout_sequence([MathRun(text="1"), nary], 12.0, "Cambria Math"))
    assert next(op.x for op in ops if op.text == "∑") >= one + 1.5


@pytest.mark.parametrize("chars", ["()", "[]", "{}"])
def test_tall_brackets_open_towards_their_content(qapp, chars) -> None:
    for ch in chars:
        op = _make_bracket_op(ch, 0.0, 60.0, 30.0, 12.0, "Cambria Math")
        assert isinstance(op, RenderPath)
        end, middle = op.path.pointAtPercent(0.0).x(), op.path.pointAtPercent(0.5).x()
        assert (middle < end) == (ch == chars[0])
