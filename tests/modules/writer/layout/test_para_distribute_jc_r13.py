# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Distributed text fills every line, the last one too, letter by letter (#1159)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.layout.portions import LayoutLine, layout_paragraph
from atboffice.modules.writer.layout.table_autofit import content_widths
from atboffice.modules.writer.models.document import (
    BreakItem,
    Cell,
    Document,
    Paragraph,
    TabItem,
    TextItem,
)
from atboffice.modules.writer.views.canvas_view import WriterCanvasView

FIXTURE = (
    Path(__file__).parents[3]
    / "docs/word/craft/libreoffice__4378e63a43ba__para-adjust-distribute.docx"
)


def _paragraph(*runs: Any, jc: str = "distribute", bidi: bool = False) -> Paragraph:
    p = Paragraph(runs=[TextItem(r) if isinstance(r, str) else r for r in runs])
    p.p_pr.jc, p.p_pr.jc_explicit = jc, True
    p.p_pr.bidi = bidi
    return p


def _lines(p: Paragraph, width: float = 300.0) -> list[LayoutLine]:
    return layout_paragraph(p=p, container_width=width, doc=Document()).lines


def _places(canvas: WriterCanvasView, line: LayoutLine) -> list[float]:
    geometry = canvas._line_geometry(line)
    end = line.portions[-1].char_offset + line.portions[-1].length
    return [geometry.offset_to_pt(i) for i in range(end + 1)]


def test_the_line_of_the_file_is_filled(qapp: Any) -> None:
    canvas = WriterCanvasView(read_docx(FIXTURE))
    page = canvas.pagination.pages[0]
    spread, plain = (f.p_layout.lines[0] for f in page.regions[0].columns[0].fragments[:2])
    assert spread.width == pytest.approx(page.body_width)
    places = _places(canvas, spread)
    assert places[0] == pytest.approx(0.0)
    assert places[-1] == pytest.approx(page.body_width, abs=1.5)
    steps = [b - a for a, b in zip(places, places[1:])]
    gap = spread.portions[0].letter_spacing
    assert gap > 30.0
    assert all(gap < step < gap + 14.0 for step in steps[:-1])  # each letter, then the gap
    assert steps[-1] < 6.0  # nothing after the full stop

    assert plain.jc == "left"
    assert plain.width < 60.0
    assert all(po.letter_spacing == 0.0 for po in plain.portions)


def test_every_line_is_filled(qapp: Any) -> None:
    text = "The quick brown fox jumps over the lazy dog and runs away from it. " * 3
    lines = _lines(_paragraph(text + "End   "))
    assert len(lines) > 3
    assert [round(line.width, 3) for line in lines] == [300.0] * len(lines)
    last = [po for po in lines[-1].portions if po.text.strip()][-1]
    assert last.tail_spacing == pytest.approx(last.letter_spacing)


def test_a_line_before_a_break_and_east_asian_text(qapp: Any) -> None:
    first, second = _lines(_paragraph("ab", BreakItem(break_type="line"), "分散对齐"))
    assert first.width == second.width == pytest.approx(300.0)
    assert len({round(po.letter_spacing, 3) for po in second.portions}) == 1


@pytest.mark.parametrize("text", ["", "x", "   "])
def test_nothing_to_spread(qapp: Any, text: str) -> None:
    (line,) = _lines(_paragraph(text))
    assert line.jc == "left"
    assert all(po.letter_spacing == 0.0 for po in line.portions)


def test_only_the_text_after_a_tab_is_spread(qapp: Any) -> None:
    (line,) = _lines(_paragraph("ab", TabItem(), "cd"))
    before, _tab, after = line.portions
    assert before.letter_spacing == 0.0
    assert after.letter_spacing > 100.0
    assert line.width == pytest.approx(300.0)


def test_joined_letters_stay_together(qapp: Any) -> None:
    (line,) = _lines(_paragraph("مرحبا", bidi=True))
    assert line.jc == "right"
    assert all(po.letter_spacing == 0.0 for po in line.portions)


def test_right_to_left_text_fills_the_line(qapp: Any) -> None:
    doc = Document()
    doc.main.blocks = [_paragraph("שלום", bidi=True)]
    canvas = WriterCanvasView(doc)
    page = canvas.pagination.pages[0]
    line = page.regions[0].columns[0].fragments[0].p_layout.lines[0]
    places = _places(canvas, line)
    assert max(places) == pytest.approx(page.body_width, abs=2.0)
    assert min(places) == pytest.approx(0.0, abs=2.0)


def test_justified_text_is_as_before(qapp: Any) -> None:
    lines = _lines(_paragraph("The quick brown fox jumps over the lazy dog. " * 3, jc="both"))
    assert lines[0].jc == "both"
    assert lines[-1].jc == "left"
    assert lines[-1].width < 299.0
    assert all(po.letter_spacing == 0.0 for line in lines for po in line.portions)


def test_a_column_is_as_wide_as_the_text_not_the_spread(qapp: Any) -> None:
    doc = Document()
    spread = content_widths(doc, Cell(blocks=[_paragraph("two words")]), None)
    plain = content_widths(doc, Cell(blocks=[_paragraph("two words", jc="left")]), None)
    assert spread == pytest.approx(plain)
