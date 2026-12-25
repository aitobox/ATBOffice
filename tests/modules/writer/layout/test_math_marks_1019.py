# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Formula marks, limits and equation arrays are laid out and painted (#1019)."""

from pathlib import Path
from typing import Any

import pytest
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.layout.math_layout import (
    RenderText,
    layout_math_item,
    paint_math,
)
from atboffice.modules.writer.models.omml import OfficeMathItem, parse_omml

DOC = (
    Path(__file__).parents[3]
    / "docs/word/craft/libreoffice__0f863bd20774__math-overbrace_underbrace.docx"
)


def _run(text: str) -> str:
    return f"<m:r><m:t>{text}</m:t></m:r>"


def _omml(inner: str) -> OfficeMathItem:
    return parse_omml(f"<m:oMath>{inner}</m:oMath>")


def _paint(painter: QPainter, item: OfficeMathItem, x: float, y: float, zoom: float) -> None:
    """Paint ``zoom`` pixels to the point, glyphs included, as the canvas does."""
    paint_math(painter, item, x, y, zoom, 72.0 / painter.device().logicalDpiY())


def _ink_rows(item: OfficeMathItem) -> tuple[int, int]:
    """First and last painted row, relative to the baseline."""
    image = QImage(300, 200, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    _paint(painter, item, 20.0, 100.0, 4.0)
    painter.end()
    rows = [
        y
        for y in range(image.height())
        if any(image.pixelColor(x, y).lightness() < 128 for x in range(image.width()))
    ]
    assert rows, "nothing was painted"
    return rows[0] - 100, rows[-1] - 100


def test_overbrace_and_underbrace_document_shows_its_formulas(qapp: Any) -> None:
    doc = read_docx(DOC)
    items = [
        run
        for p in doc.main.blocks
        for run in getattr(p, "runs", [])
        if isinstance(run, OfficeMathItem)
    ]
    assert len(items) == 2
    texts = []
    for item in items:
        box = layout_math_item(item)
        assert box.width > 0 and box.height > 0
        texts.append("".join(op.text for op in box.render_ops if isinstance(op, RenderText)))
        _ink_rows(item)
    assert [sorted(t) for t in texts] == [sorted("abcd4"), sorted("xyz3")]


@pytest.mark.parametrize(
    ("inner", "above"),
    [
        (
            '<m:groupChr><m:groupChrPr><m:chr m:val="⏞"/><m:pos m:val="top"/></m:groupChrPr>'
            f"<m:e>{_run('abc')}</m:e></m:groupChr>",
            True,
        ),
        (f"<m:groupChr><m:e>{_run('abc')}</m:e></m:groupChr>", False),
        (f'<m:bar><m:barPr><m:pos m:val="top"/></m:barPr><m:e>{_run("abc")}</m:e></m:bar>', True),
        (f'<m:bar><m:barPr><m:pos m:val="bot"/></m:barPr><m:e>{_run("abc")}</m:e></m:bar>', False),
        (f"<m:acc><m:e>{_run('abc')}</m:e></m:acc>", True),
        (
            f'<m:acc><m:accPr><m:chr m:val="&#x308;"/></m:accPr><m:e>{_run("abc")}</m:e></m:acc>',
            True,
        ),
        (f"<m:limUpp><m:e>{_run('abc')}</m:e><m:lim>{_run('n')}</m:lim></m:limUpp>", True),
        (f"<m:limLow><m:e>{_run('abc')}</m:e><m:lim>{_run('n')}</m:lim></m:limLow>", False),
    ],
)
def test_marks_add_height_on_their_own_side(qapp: Any, inner: str, above: bool) -> None:
    plain = _omml(_run("abc"))
    marked = _omml(inner)
    a, b = layout_math_item(plain), layout_math_item(marked)
    top, bottom = _ink_rows(plain)
    marked_top, marked_bottom = _ink_rows(marked)
    if above:
        assert b.ascent > a.ascent and b.descent == pytest.approx(a.descent)
        assert marked_top < top and marked_bottom <= bottom + 1
    else:
        assert b.descent > a.descent and b.ascent == pytest.approx(a.ascent)
        assert marked_bottom > bottom and marked_top >= top - 1


def test_equation_array_lines_up_at_its_marks(qapp: Any) -> None:
    rows = "".join(f"<m:e>{_run(t)}</m:e>" for t in ("x&amp;=1", "long&amp;=2"))
    box = layout_math_item(_omml(f"<m:eqArr>{rows}</m:eqArr>"))
    texts = [op for op in box.render_ops if isinstance(op, RenderText)]
    assert "&" not in "".join(op.text for op in texts)
    signs = [op for op in texts if op.text == "="]
    assert len(signs) == 2
    assert signs[0].x == pytest.approx(signs[1].x)
    assert signs[1].y > signs[0].y


def test_strokes_grow_with_the_zoom_and_not_faster(qapp: Any) -> None:
    """The pen used to be scaled twice, which turned marks into blobs when zoomed in."""
    item = _omml(f'<m:bar><m:barPr><m:pos m:val="top"/></m:barPr><m:e>{_run("abc")}</m:e></m:bar>')
    layout_math_item(item)

    def thickness(zoom: float) -> int:
        image = QImage(700, 400, QImage.Format.Format_RGB32)
        image.fill(QColor("white"))
        painter = QPainter(image)
        _paint(painter, item, 20.0, 250.0, zoom)
        painter.end()
        x = 20 + int(item.layout_box.width * zoom / 2)
        column = [image.pixelColor(x, y).lightness() < 128 for y in range(400)]
        first = column.index(True)
        return column.index(False, first) - first

    assert thickness(8.0) <= 2 * thickness(4.0) + 1
    assert thickness(8.0) <= 8.0 * 12.0 * 0.06 + 2


@pytest.mark.parametrize(
    "family", ["Cambria Math", "DejaVu Sans", "Liberation Serif", "Noto Sans CJK SC"]
)
@pytest.mark.parametrize(
    "inner",
    [
        '<m:bar><m:barPr><m:pos m:val="top"/></m:barPr><m:e>{}</m:e></m:bar>',
        '<m:bar><m:barPr><m:pos m:val="bot"/></m:barPr><m:e>{}</m:e></m:bar>',
        "<m:acc><m:e>{}</m:e></m:acc>",
        '<m:acc><m:accPr><m:chr m:val="&#x308;"/></m:accPr><m:e>{}</m:e></m:acc>',
    ],
)
def test_marks_do_not_touch_tall_or_deep_letters(qapp: Any, inner: str, family: str) -> None:
    """Whatever face stands in for the mathematics font, there is a blank row between."""
    item = _omml(inner.format(_run("bgd")))
    layout_math_item(item, 12.0, family)
    zoom = 8.0
    image = QImage(400, 400, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    _paint(painter, item, 20.0, 200.0, zoom)
    painter.end()
    rows = [
        any(image.pixelColor(x, y).lightness() < 250 for x in range(image.width()))
        for y in range(image.height())
    ]
    first, last = rows.index(True), len(rows) - 1 - rows[::-1].index(True)
    assert not all(rows[first : last + 1])
