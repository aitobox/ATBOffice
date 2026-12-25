# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Space before a paragraph at the top of a page: when Word keeps it, when it drops it.

Word 2010 screenshots (#985, and ``complex2010`` of the round 3 comparison) show it kept at
the start of the document. The other cases use the numbers measured in Word in modes 14 and
15: 20pt after, then 36pt before, leaves 16pt where the space is kept and 0 where it is not.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from atboffice.modules.writer.io import read_docx
from atboffice.modules.writer.layout.pagination import PageFragment, paginate_document
from atboffice.modules.writer.models.document import (
    BreakItem,
    Document,
    Paragraph,
    TextItem,
    reindex,
)
from atboffice.modules.writer.models.drawing import FloatProperties, PictureItem, WrapMode
from atboffice.modules.writer.models.properties import (
    ColumnsProperties,
    ParagraphProperties,
    SectionProperties,
    SpacingProperties,
)

CRAFT = Path(__file__).parents[3] / "docs" / "word" / "craft"


def _para(
    text: str = "Text",
    before: float = 0.0,
    after: float = 0.0,
    *,
    runs: list[Any] | None = None,
    sect: SectionProperties | None = None,
    auto: bool = False,
    **p_pr: Any,
) -> Paragraph:
    sp = SpacingProperties(before=before, after=after)
    if auto:
        sp.before_auto = True
    return Paragraph(
        runs=[TextItem(text)] if runs is None else runs,
        p_pr=ParagraphProperties(sp=sp, **p_pr),
        sect=sect,
    )


def _doc(*paras: Paragraph, mode: int | None = 14) -> Document:
    doc = Document()
    if mode is not None:
        doc.settings["compat"] = mode
    doc.main.blocks = list(paras)
    reindex(doc)
    return doc


def _tops(doc: Document) -> list[PageFragment]:
    """First fragment of each page."""
    return [p.regions[0].columns[0].fragments[0] for p in paginate_document(doc).pages]


@pytest.mark.parametrize("mode", [None, 12, 14, 15])
def test_document_start_keeps_space(mode: int | None) -> None:
    doc = _doc(_para("First", 24.0), _para("Second"), mode=mode)
    first, second = paginate_document(doc).pages[0].regions[0].columns[0].fragments
    assert (first.top, first.space_before) == (24.0, 24.0)
    assert second.top == pytest.approx(24.0 + first.height)


@pytest.mark.parametrize(
    ("name", "space", "pages"),
    [
        ("openxml-sdk__38054008ad6d__style2.docx", 24.0, 4),
        ("openxml-sdk__c2b7024786e1__complex2010.docx", 12.0, 9),
    ],
)
def test_word_2010_references_start_below_the_margin(name: str, space: float, pages: int) -> None:
    tops = _tops(read_docx(CRAFT / name))
    assert tops[0].top == pytest.approx(space)
    assert len(tops) == pages  # as many as Word saved in docProps/app.xml


def test_automatic_space_is_not_drawn_at_document_start() -> None:
    assert _tops(_doc(_para("First", auto=True)))[0].top == 0.0


@pytest.mark.parametrize("mode", [14, 15])
@pytest.mark.parametrize(
    ("after", "before", "kept"),
    [(0.0, 36.0, 36.0), (20.0, 36.0, 16.0), (40.0, 36.0, 0.0), (20.0, 10.0, 0.0)],
)
def test_next_page_section_keeps_space_less_the_space_after(
    mode: int, after: float, before: float, kept: float
) -> None:
    doc = _doc(_para("One", after=after, sect=SectionProperties()), _para("Two", before), mode=mode)
    doc.sect = SectionProperties(sect_type="nextPage")
    tops = _tops(doc)
    assert len(tops) == 2
    assert tops[1].top == pytest.approx(kept)


@pytest.mark.parametrize("sect_type", ["oddPage", "continuous"])
def test_other_section_starts_are_unchanged(sect_type: str) -> None:
    """Not measured in Word: they place the paragraph as before."""
    doc = _doc(_para("One", sect=SectionProperties()), _para("Two", 36.0))
    doc.sect = SectionProperties(sect_type=sect_type)
    region = paginate_document(doc).pages[-1].regions[-1]
    assert region.columns[0].fragments[0].top == 0.0


@pytest.mark.parametrize(("mode", "kept"), [(None, 16.0), (12, 16.0), (14, 16.0), (15, 0.0)])
def test_page_break_before_keeps_space_below_mode_15(mode: int | None, kept: float) -> None:
    doc = _doc(_para("One", after=20.0), _para("Two", 36.0, page_break_before=True), mode=mode)
    tops = _tops(doc)
    assert len(tops) == 2
    assert tops[1].top == pytest.approx(kept)


@pytest.mark.parametrize("mode", [12, 14, 15])
@pytest.mark.parametrize("own_paragraph", [True, False])
def test_manual_page_break_drops_space(mode: int, own_paragraph: bool) -> None:
    brk = BreakItem(break_type="page")
    first = (
        [_para("One"), _para(runs=[brk])] if own_paragraph else [_para(runs=[TextItem("One"), brk])]
    )
    tops = _tops(_doc(*first, _para("Two", 36.0), mode=mode))
    assert len(tops) == 2
    assert tops[1].top == 0.0


def test_column_break_drops_space() -> None:
    doc = _doc(_para(runs=[TextItem("One"), BreakItem(break_type="column")]), _para("Two", 36.0))
    doc.sect = SectionProperties(cols=ColumnsProperties(num=2))
    column = paginate_document(doc).pages[0].regions[0].columns[1]
    assert column.fragments[0].top == 0.0


@pytest.mark.parametrize("mode", [12, 14, 15])
def test_text_flowing_on_drops_space(mode: int) -> None:
    tops = _tops(_doc(*[_para(f"P{i}", 36.0) for i in range(40)], mode=mode))
    assert len(tops) > 2
    assert tops[0].top == 36.0
    assert [t.top for t in tops[1:]] == [0.0] * (len(tops) - 1)


def test_rest_of_a_split_first_paragraph_starts_at_the_margin() -> None:
    tops = _tops(_doc(_para("word " * 3000, 24.0)))
    assert len(tops) > 1
    assert tops[0].top == 24.0
    assert tops[1].top == 0.0


def test_paragraph_after_a_leading_frame_does_not_inherit_its_space() -> None:
    frame = _para("Frame", 24.0, frame_pr={"w": "100", "hAnchor": "page", "vAnchor": "page"})
    assert _tops(_doc(frame, _para("Body", 6.0)))[0].top == 0.0


def test_space_taller_than_the_page_does_not_push_the_text_off_it() -> None:
    doc = _doc(_para("First", 1000.0))
    page = paginate_document(doc).pages[0]
    assert page.regions[0].columns[0].fragments[0].top == 0.0


def test_float_of_the_first_paragraph_follows_its_text() -> None:
    pic = PictureItem(
        width=20.0,
        height=20.0,
        float_pr=FloatProperties(wrap=WrapMode.SQUARE),
    )
    page = paginate_document(_doc(_para(runs=[pic, TextItem("First")], before=24.0))).pages[0]
    assert page.float_boxes[0].y == pytest.approx(page.body_top + 24.0)


@pytest.mark.parametrize("edited", ["previous", "heading", "first"])
def test_incremental_layout_matches_a_full_one(edited: str) -> None:
    """The space kept depends on the paragraph before, so an edit there must reach it."""
    paras = [_para(f"P{i}", 6.0, 20.0) for i in range(60)]
    paras[30] = _para("Heading", 36.0, page_break_before=True)
    doc = _doc(*paras)
    before = paginate_document(doc)
    target = paras[{"previous": 29, "heading": 30, "first": 0}[edited]]
    target.p_pr.sp = SpacingProperties(before=30.0, after=5.0)

    def places(result: Any) -> list[tuple[int, float]]:
        return [
            (f.paragraph.id, round(f.top, 3))
            for p in result.pages
            for f in p.regions[0].columns[0].fragments
        ]

    quick = places(paginate_document(doc, prev_result=before, dirty_para_ids={target.id}))
    del doc._layout_cache
    assert quick == places(paginate_document(doc))
    assert quick != places(before)
