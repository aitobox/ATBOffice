# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Inline pictures on a document grid stay inside their line (#832)."""

from __future__ import annotations

import pytest

from atboffice.modules.writer.layout.portions import layout_paragraph
from atboffice.modules.writer.models.document import Document, Paragraph, TextItem
from atboffice.modules.writer.models.drawing import PictureItem

TEXT = "The quick brown fox jumps over the lazy dog, again and again and again. " * 3


def _grid_doc() -> Document:
    doc = Document()
    doc.sect.doc_grid.type = "lines"
    doc.sect.doc_grid.line_pitch = 15.6
    return doc


@pytest.mark.parametrize("height", [20.0, 45.0, 89.99, 200.0])
def test_picture_line_keeps_its_baseline_above_the_next_line(height: float) -> None:
    doc = _grid_doc()
    para = Paragraph(runs=[PictureItem(name="p", width=60.0, height=height), TextItem(TEXT)])
    lines = layout_paragraph(para, 432.0, section_props=doc.sect, doc=doc).lines
    assert len(lines) > 1
    first, second = lines[0], lines[1]
    assert first.baseline <= first.bottom <= second.top + 0.01 < second.baseline
    assert first.baseline - first.ascent >= first.top - 0.01  # nor out at the top


def test_text_lines_keep_their_place_on_the_grid() -> None:
    doc = _grid_doc()
    lines = layout_paragraph(
        Paragraph(runs=[TextItem(TEXT)]), 432.0, section_props=doc.sect, doc=doc
    ).lines
    line = lines[0]
    above = line.baseline - line.top - line.ascent
    below = line.bottom - line.baseline - line.descent
    assert above == pytest.approx(below, abs=0.5)
