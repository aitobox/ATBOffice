# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Tabs after one that went to a left stop at the margin do not fill more lines (#1176)."""

from __future__ import annotations

from pathlib import Path

import pytest

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.layout.pagination import paginate_document
from atboffice.modules.writer.layout.portions import LayoutLine, PortionType, layout_paragraph
from atboffice.modules.writer.models.document import Document, Paragraph, TabItem, TextItem
from atboffice.modules.writer.models.properties import ParagraphProperties, TabStop

SAMPLE = (
    Path(__file__).parents[3]
    / "docs/word/craft/libreoffice__1738a331454e__tdf142404_tabOverMarginC15.docx"
)
WIDTH = 481.9


def _text(line: LayoutLine) -> str:
    return "".join(p.text for p in line.portions if p.type is not PortionType.TAB)


def _tabs(line: LayoutLine) -> list[float]:
    return [p.width for p in line.portions if p.type is PortionType.TAB]


def _lines(tabs: int, stops: list[TabStop], after: str = "after") -> list[LayoutLine]:
    para = Paragraph(
        runs=[TextItem("Name: "), *(TabItem() for _ in range(tabs)), TextItem(after)],
        p_pr=ParagraphProperties(tabs=stops),
    )
    return layout_paragraph(para, WIDTH, doc=Document()).lines


def test_sample_has_one_leader_and_the_text_right_below() -> None:
    pages = paginate_document(read_docx(SAMPLE)).pages
    lines = [
        line
        for page in pages
        for region in page.regions
        for column in region.columns
        for frag in column.fragments
        for line in frag.lines
    ]
    assert _text(lines[0]).startswith("He heard quiet steps behind him.")
    assert _text(lines[1]).startswith("Was there another crook")
    assert _text(lines[-1]).rstrip().endswith("on his wrists?")
    assert all(_text(line).strip() for line in lines)
    assert len(pages) == 1
    widths = _tabs(lines[0])
    assert len(widths) == 13
    assert widths[0] > 200 and not any(widths[1:])
    assert not any(_tabs(line) for line in lines[1:])


@pytest.mark.parametrize("pos", [WIDTH, WIDTH + 40.0])
def test_tabs_to_a_left_stop_at_or_beyond_the_margin(pos: float) -> None:
    first, second = _lines(4, [TabStop(pos=pos, align="left", leader="underscore")])
    assert first.width == pytest.approx(WIDTH, abs=0.02)
    assert _tabs(first)[1:] == [0.0, 0.0, 0.0]
    assert _text(second) == "after"


def test_one_tab_to_the_margin_stays_on_its_line() -> None:
    first, second = _lines(1, [TabStop(pos=WIDTH, align="left", leader="underscore")])
    assert _text(first).strip() == "Name:" and len(_tabs(first)) == 1
    assert _text(second) == "after"


def test_stops_inside_the_line_are_used_one_after_the_other() -> None:
    stops = [TabStop(pos=100.0), TabStop(pos=200.0), TabStop(pos=300.0)]
    (line,) = _lines(3, stops)
    assert all(width > 0 for width in _tabs(line))
    assert sum(p.width for p in line.portions[:-1]) == pytest.approx(300.0, abs=0.02)


def test_default_stops_still_wrap() -> None:
    lines = _lines(20, [])
    assert len(lines) == 2
    assert all(width > 0 for line in lines for width in _tabs(line))


def test_right_stop_at_the_margin_keeps_its_text_beside_the_leader() -> None:
    (line,) = _lines(1, [TabStop(pos=WIDTH, align="right", leader="dot")], after="12")
    assert _text(line).endswith("12")
    assert line.width == pytest.approx(WIDTH, abs=0.02)
