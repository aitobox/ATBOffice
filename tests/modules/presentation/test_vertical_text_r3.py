# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Vertical text breaks into the columns PowerPoint 2010 makes (#861)."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtGui import QColor, QFont, QFontMetricsF

from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.models.text import Paragraph, TextBody, TextRun
from atboffice.modules.presentation.views.vertical_layout import layout_columns
from atboffice.modules.presentation.views.vertical_text import VERTICAL_FORMS, vertical_glyph

OFFICE = Path(__file__).parents[2] / "fixtures" / "pptx_r3" / "office_vertical.pptx"


def _columns(body: TextBody, height: float) -> list:
    return layout_columns(body, height, lambda _c: QColor("black"), 1.0)


def _texts(body: TextBody, height: float) -> list[str]:
    return ["".join(c.text for c in col.cells) for col in _columns(body, height)]


def _body(text: str, vert: str = "eaVert", size: float = 20.0) -> TextBody:
    return TextBody(vert=vert, paragraphs=[Paragraph(runs=[TextRun(text=text, size=size)])])


def test_vertical_office_text_box_has_powerpoints_three_columns(qapp) -> None:
    shape = read_pptx(OFFICE).slides[0].shapes[-1]
    assert shape.text.vert == "wordArtVert"
    _left, top, _right, bottom = shape.text.insets
    columns = _columns(shape.text, shape.h - top - bottom)
    texts = ["".join(c.text for c in col.cells) for col in columns]
    assert [t.strip() for t in texts] == ["春眠不觉晓", "处处闻啼鸟", "2026"]
    # In the reference picture five characters take 144 pt and a column 34 pt.
    assert columns[0].length == pytest.approx(144, abs=2)
    assert columns[0].width * columns[0].pitch == pytest.approx(34.3, abs=0.5)


def test_vertical_east_asian_text_keeps_its_full_width_advance(qapp) -> None:
    # eaVert sets the characters solid: PowerPoint's columns advance by one font size.
    (column,) = _columns(_body("一二三"), 200.0)
    assert [c.step for c in column.cells] == [20.0, 20.0, 20.0]


@pytest.mark.parametrize("vert", ["eaVert", "wordArtVert"])
@pytest.mark.parametrize("brk", ["\n", "\r", "\r\n", "\v"])
def test_vertical_line_breaks_leave_no_cell(qapp, vert: str, brk: str) -> None:
    assert _texts(_body(f"一二{brk}三四", vert), 400.0) == ["一二", "三四"]


def test_vertical_text_has_vertical_quotes(qapp) -> None:
    quotes = {"“": "﹁", "”": "﹂", "‘": "﹃", "’": "﹄"}
    assert {q: VERTICAL_FORMS[q] for q in quotes} == quotes
    font = QFont("Noto Sans CJK SC")
    for quote, form in quotes.items():
        has_form = QFontMetricsF(font).inFontUcs4(ord(form))
        assert vertical_glyph(quote, font) == ((form, False) if has_form else (quote, True))
