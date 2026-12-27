# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1119: ``fromWordArt`` text keeps filling its shape; lines of an arch are concentric."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QFont

from atboffice.modules.common.wordart_arcs import follow_path_lines
from atboffice.modules.presentation.models.text import TextBody
from atboffice.modules.presentation.views.shape_item import ShapeGraphicsItem
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from atboffice.modules.presentation.views.text_editor import ShapeTextEditorItem
from tests.presentation.pptx_r9_helpers import NS, edited, fixture, load, names, part, save

DECK = "tdf125573_FontWorkScaleX"
RECT = QRectF(0, 0, 340, 170)
LINES = ["This is a long, long first line.", "Second line short"]


def _wordart(pres):
    return pres.slides[0].shapes[0]


def test_the_mark_and_the_missing_sizes_survive_saving() -> None:
    before, after, data = edited(DECK)
    for xml in (before, after):
        body = xml.find(".//p:sp/p:txBody", NS)
        assert body.find("a:bodyPr", NS).get("fromWordArt") == "1"
        assert [r.get("sz") for r in body.iterfind(".//a:rPr", NS)] == [None, None]
    assert names(fixture(DECK)) <= names(data)


def test_ordinary_text_still_says_its_size() -> None:
    pres = load(DECK)
    body = _wordart(pres).text
    body.from_wordart = False
    for para in body.paragraphs:
        for run in para.runs:
            run.size_inherited = None
    xml = part(save(pres)).find(".//p:sp/p:txBody", NS)
    assert xml.find("a:bodyPr", NS).get("fromWordArt") is None
    assert {r.get("sz") for r in xml.iterfind(".//a:rPr", NS)} == {"1800"}


def test_a_size_the_person_sets_is_saved() -> None:
    pres = load(DECK)
    run = _wordart(pres).text.paragraphs[0].runs[0]
    assert run.fills_warp
    run.size = 30.0
    assert not run.fills_warp
    sizes = [r.get("sz") for r in part(save(pres)).iterfind(".//p:txBody//a:rPr", NS)]
    assert sizes[:2] == ["3000", None]


def test_copies_and_undo_snapshots_keep_filling_the_shape() -> None:
    body = _wordart(load(DECK)).text
    copy = TextBody.from_dict(body.to_dict())
    assert copy.from_wordart and copy.paragraphs[0].runs[0].fills_warp


def test_typing_in_the_shape_keeps_the_wordart(qapp) -> None:
    shape = _wordart(load(DECK))
    body = shape.text
    out = ShapeTextEditorItem(ShapeGraphicsItem(shape)).to_text_body()
    assert (out.warp, out.warp_adj, out.from_wordart) == (body.warp, body.warp_adj, True)
    assert all(run.fills_warp for para in out.paragraphs for run in para.runs)


def test_unsized_lines_fill_the_arc(qapp) -> None:
    guides = {"adj": 19365424.0}
    small = follow_path_lines(LINES, QFont("Carlito"), 18, "textArchDown", RECT, guides)
    full = follow_path_lines(LINES, QFont("Carlito"), None, "textArchDown", RECT, guides)
    assert len(small) == len(full) == 2
    # PowerPoint draws this text at about 48.5 points: the first line reaches the arc's end.
    assert full[0].boundingRect().right() > RECT.right() - 5
    assert small[0].boundingRect().right() < RECT.width() * 0.6
    assert full[1].boundingRect().left() < full[0].boundingRect().left() - 40


@pytest.mark.parametrize(("warp", "outside"), [("textArchDown", True), ("textArchUp", False)])
def test_later_lines_stand_below_the_first(qapp, warp, outside) -> None:
    first, second = follow_path_lines(
        ["one line", "one line"], QFont("Carlito"), 18, warp, RECT, {}, "ctr"
    )
    assert second.boundingRect().center().y() > first.boundingRect().center().y() + 15
    assert (second.boundingRect().bottom() > RECT.bottom()) is outside


@pytest.mark.parametrize("warp", ["textArchDown", "textArchUp", "textCircle", "textButton"])
@pytest.mark.parametrize("count", [1, 2, 9])
@pytest.mark.parametrize("size", [None, 18, 400])
def test_any_number_of_lines_is_drawn(qapp, warp, count, size) -> None:
    paths = follow_path_lines(["Arc"] * count, QFont("Carlito"), size, warp, RECT)
    assert paths and not any(path.isEmpty() for path in paths)
    assert max(p.boundingRect().height() for p in paths) < 1000


def test_no_lines_draw_nothing(qapp) -> None:
    assert follow_path_lines(["  "], QFont(), None, "textArchUp", RECT) == []
    assert follow_path_lines(["a"], QFont(), None, "textArchUp", QRectF()) == []


def test_the_slide_shows_the_gradient_and_the_outline(qapp) -> None:
    pres = load(DECK)
    image = render_slide_high_fidelity(pres.slides[0], pres, 1440, round(1440 * pres.h / pres.w))
    seen = [image.pixelColor(x, y) for y in range(0, image.height(), 2) for x in range(0, 1440, 2)]
    yellow = [c for c in seen if c.red() > 240 and c.green() > 200 and c.blue() < 60]
    red = [c for c in seen if c.red() > 240 and c.green() < 90 and c.blue() < 60]
    black = [c for c in seen if c.lightness() < 40]
    assert min(len(yellow), len(red), len(black)) > 50
