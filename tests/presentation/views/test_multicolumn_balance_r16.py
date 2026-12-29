# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1217: text columns are filled one after the other, as PowerPoint does."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRectF

from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.models.text import Paragraph, TextBody, TextRun
from tests.test_lectern_text_defaults import _render_columns, _text_rect

DECK = Path(__file__).parents[2] / "docs/powerpoint/pptx/openxml-sdk__main_bodyPr_rtlCol.pptx"


def test_the_deck_breaks_its_columns_where_powerpoint_does(qapp, monkeypatch) -> None:
    shape = read_pptx(DECK).slides[0].shapes[0]
    first, second, third = _render_columns(shape.text, _text_rect(shape), monkeypatch)
    assert first[-1] == "determine which" and len(first) == 8
    assert second[0] == "column overflow"
    assert third[0].startswith("Insert Text box")


def _lines(count: int) -> TextBody:
    paragraphs = [Paragraph(runs=[TextRun(text=f"line {i}", size=18.0)]) for i in range(count)]
    return TextBody(cols=2, col_gap=10.0, paragraphs=paragraphs)


def test_short_text_stays_in_the_first_column(qapp, monkeypatch) -> None:
    columns = _render_columns(_lines(4), QRectF(0, 0, 300, 200), monkeypatch)
    assert [len(c) for c in columns] == [4]


def test_the_second_column_takes_what_the_first_cannot_hold(qapp, monkeypatch) -> None:
    columns = _render_columns(_lines(6), QRectF(0, 0, 300, 100), monkeypatch)
    assert [len(c) for c in columns] == [4, 2]
