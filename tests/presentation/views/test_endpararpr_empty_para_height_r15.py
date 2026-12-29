# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1209: an empty paragraph is as high as the size of its ``a:endParaRPr``."""

from __future__ import annotations

from typing import Any

import pytest

from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.models.text import Paragraph, TextBody, TextRun
from atboffice.modules.presentation.views.shape_item import ShapeGraphicsItem
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from atboffice.modules.presentation.views.text_editor import (
    ShapeTextEditorItem,
    empty_paragraph_size,
    measure_text_body_height,
    solve_norm_autofit_scale,
)
from tests.presentation.pptx_r9_helpers import NS, edited, load

DECK = "tdf149961-autofitIndentation"


def _body(end_props: dict[str, Any], empty: int = 3) -> TextBody:
    text = [Paragraph(level=0, runs=[TextRun(text="Text", size=20.0)]) for _ in range(2)]
    middle = [Paragraph(level=0, end_props=dict(end_props)) for _ in range(empty)]
    return TextBody(paragraphs=[text[0], *middle, text[1]])


def _editor(body: TextBody) -> ShapeTextEditorItem:
    shape = Shape(id="s", type="text", x=0, y=0, w=300, h=300, text=body)
    return ShapeTextEditorItem(ShapeGraphicsItem(shape))


def _text_rows(pres: Presentation, shape: Shape) -> list[float]:
    """The top of each line with ink in ``shape``, in points."""
    image = render_slide_high_fidelity(pres.slides[0], pres, 960, round(960 * pres.h / pres.w))
    k = 960 / pres.w
    xs = range(round((shape.x + 95) * k), round((shape.x + 250) * k))
    ys = range(round(shape.y * k), round((shape.y + shape.h) * k))
    inked = [y for y in ys if any(image.pixelColor(x, y).lightness() < 128 for x in xs)]
    return [y / k for y in inked if y - 1 not in inked]


@pytest.mark.parametrize("size", [None, 0, -4.0, "x", float("nan")])
def test_sizes_that_say_nothing(size: Any) -> None:
    assert empty_paragraph_size(Paragraph(end_props={"sz": size}), 18.0) == 18.0


def test_only_empty_paragraphs_take_the_size_of_their_end() -> None:
    assert empty_paragraph_size(Paragraph(end_props={"sz": 96.0}), 18.0) == 96.0
    text = Paragraph(runs=[TextRun(text="x")], end_props={"sz": 96.0})
    assert empty_paragraph_size(text, 18.0) == 18.0


def test_the_measured_height(qapp: Any) -> None:
    small = measure_text_body_height(_body({"sz": 10.0}), 300.0)
    large = measure_text_body_height(_body({"sz": 40.0}), 300.0)
    assert large - small == pytest.approx(3 * 30.0 * 1.2, abs=1.0)


def test_autofit_makes_room_for_them(qapp: Any) -> None:
    small, _reduction = solve_norm_autofit_scale(_body({"sz": 10.0}), 300.0, 150.0)
    large, _reduction = solve_norm_autofit_scale(_body({"sz": 40.0}), 300.0, 150.0)
    assert small == 1.0 and large < 0.9


def test_the_inline_editor(qapp: Any) -> None:
    small, large = (_editor(_body({"sz": size})) for size in (10.0, 40.0))
    heights = [e.document().size().height() for e in (small, large)]
    assert heights[1] - heights[0] > 80.0
    # The paragraphs are still empty, and their ends say the same.
    back = large.to_text_body().paragraphs
    assert [(p.runs, p.end_props) for p in back[1:4]] == [([], {"sz": 40.0})] * 3


def test_the_lines_of_the_deck_are_as_far_apart_as_in_powerpoint(qapp: Any) -> None:
    pres = load(DECK)
    rows = _text_rows(pres, pres.slides[0].shapes[1])
    assert len(rows) == 2
    # PowerPoint: 248 pixels of a slide that is 1477 pixels wide in its window.
    assert rows[1] - rows[0] == pytest.approx(248 * pres.w / 1477, rel=0.12)


def test_the_paragraphs_are_saved_as_they_were(qapp: Any) -> None:
    before, after, _data = edited(DECK)
    path = ".//p:sp/p:txBody/a:p/a:endParaRPr"
    was = [el.get("sz") for el in before.findall(path, NS)]
    assert was == ["9600"] * 6
    texts = after.findall(".//p:sp", NS)[1].findall("p:txBody/a:p", NS)
    empty = [p for p in texts if p.find("a:r", NS) is None]
    assert [p.find("a:endParaRPr", NS).get("sz") for p in empty] == was
