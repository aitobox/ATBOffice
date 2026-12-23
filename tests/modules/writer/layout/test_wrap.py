# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Tight and through wrapping along sloped outlines (#835)."""

from __future__ import annotations

import pytest

from atboffice.modules.writer.layout.portions import layout_paragraph
from atboffice.modules.writer.layout.wrap import FloatBox, calculate_line_segments, polygon_span
from atboffice.modules.writer.models.document import Document, Paragraph, TextItem
from atboffice.modules.writer.models.drawing import WrapDist, WrapMode, WrapSide

TEXT = "Pictures repeatedly create enough interesting line lengths for wrapping around it. " * 4
DIAMOND = [(67.5, 0.0), (135.0, 45.0), (67.5, 90.0), (0.0, 45.0), (67.5, 0.0)]


def _diamond(mode: WrapMode, x: float = 0.0, y: float = 25.0) -> FloatBox:
    return FloatBox(
        x,
        y,
        135.0,
        90.0,
        mode,
        WrapSide.BOTH,
        WrapDist(0, 0, 9, 9),
        polygon=[(x + px, y + py) for px, py in DIAMOND],
    )


def _lay_out(fb: FloatBox, text: str = TEXT, grid: bool = True):
    doc = Document()
    if grid:
        doc.sect.doc_grid.type, doc.sect.doc_grid.line_pitch = "lines", 15.6
    return layout_paragraph(
        Paragraph(runs=[TextItem(text)]),
        432.0,
        section_props=doc.sect,
        doc=doc,
        float_boxes=[fb],
        y_offset=0.0,
        col_left=0.0,
    ).lines


@pytest.mark.parametrize("grid", [True, False])
@pytest.mark.parametrize("mode", [WrapMode.TIGHT, WrapMode.THROUGH])
@pytest.mark.parametrize("x", [0.0, 60.0, 148.0])
def test_no_text_runs_over_a_sloped_edge(mode: WrapMode, x: float, grid: bool) -> None:
    fb = _diamond(mode, x)
    for line in _lay_out(fb, grid=grid):
        span = polygon_span(fb.polygon, line.baseline - line.ascent, line.baseline + line.descent)
        if span is None:
            continue
        # Spaces at the end of a line may hang; ``width`` leaves them out.
        left, right = line.indent_left, line.indent_left + line.width
        text = "".join(po.text for po in line.portions).rstrip()
        if text:
            assert right <= span[0] + 0.01 or left >= span[1], text


@pytest.mark.parametrize("mode", [WrapMode.TIGHT, WrapMode.THROUGH])
def test_a_word_after_a_full_line_does_not_overrun_the_gap(mode: WrapMode) -> None:
    """The audit's layout: the row at the top corner has about 30 pt left of the diamond."""
    fb = _diamond(mode, y=38.35)
    text = "Paragraph 2: The quick brown fox jumps over the lazy dog repeatedly to create enough "
    for line in _lay_out(fb, text=text * 3):
        if line.top < fb.y + fb.h and line.bottom > fb.y and line.indent_left < 67.5:
            span = polygon_span(
                fb.polygon, line.baseline - line.ascent, line.baseline + line.descent
            )
            assert span is None or line.indent_left + line.width <= span[0] + 0.01


@pytest.mark.parametrize("x", [0.0, 60.0, 148.0])
def test_words_are_not_broken_to_fit_beside_the_object(x: float) -> None:
    lines = _lay_out(_diamond(WrapMode.TIGHT, x))
    words = [w for ln in lines for w in "".join(po.text for po in ln.portions).split()]
    assert words == TEXT.split()


def test_a_word_longer_than_the_line_is_still_broken() -> None:
    lines = _lay_out(_diamond(WrapMode.TIGHT), text="x" * 300)
    assert "".join(po.text for ln in lines for po in ln.portions) == "x" * 300
    assert len(lines) > 2


def test_a_corner_in_the_leading_does_not_split_the_line() -> None:
    fb = _diamond(WrapMode.TIGHT, x=100.0, y=0.0)  # its bottom corner is at y = 90
    whole = calculate_line_segments(0.0, 432.0, 86.0, 31.2, [fb], text_inset=7.0)
    assert whole == [(0.0, 432.0)]
    assert len(calculate_line_segments(0.0, 432.0, 86.0, 31.2, [fb])) == 2
