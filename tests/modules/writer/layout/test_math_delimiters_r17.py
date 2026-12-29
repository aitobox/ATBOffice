# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Delimiters that are drawn as characters have room for them (#1246)."""

from __future__ import annotations

from typing import Any

import pytest

from atboffice.modules.writer.layout.math_layout import (
    MathLayoutBox,
    RenderPath,
    RenderText,
    layout_math_item,
)
from atboffice.modules.writer.layout.portions import measure_text_width
from atboffice.modules.writer.models.omml import parse_omml

SIZE = 12.0
FRACTION = "<m:f><m:num><m:r><m:t>x</m:t></m:r></m:num><m:den><m:r><m:t>y</m:t></m:r></m:den></m:f>"


def _layout(beg: str, end: str, *items: str, sep: str = "|") -> MathLayoutBox:
    inner = "".join(
        f"<m:e>{item if item.startswith('<') else f'<m:r><m:t>{item}</m:t></m:r>'}</m:e>"
        for item in items
    )
    item = parse_omml(
        f'<m:oMath><m:d><m:dPr><m:begChr m:val="{beg}"/><m:sepChr m:val="{sep}"/>'
        f'<m:endChr m:val="{end}"/></m:dPr>{inner}</m:d></m:oMath>'
    )
    return layout_math_item(item, SIZE)


def _spans(box: MathLayoutBox) -> list[tuple[str, float, float]]:
    """Text, left and right of every character of the formula, from left to right."""
    texts = [op for op in box.render_ops if isinstance(op, RenderText)]
    return sorted(
        (
            (op.text, op.x, op.x + measure_text_width(op.text, op.font_size, op.font_family))
            for op in texts
        ),
        key=lambda span: span[1],
    )


@pytest.mark.parametrize(
    ("beg", "end"),
    [
        tuple(pair)
        for pair in (
            "\u2225\u2225",
            "\u2329\u232a",
            "\u27e8\u27e9",
            "\u27e6\u27e7",
            "||",
            "()",
            "[]",
            "{}",
        )
    ],
)
def test_no_character_reaches_into_the_next(qapp: Any, beg: str, end: str) -> None:
    box = _layout(beg, end, "5")
    spans = _spans(box)
    assert [text for text, _left, _right in spans] == [beg, "5", end]
    for (_t, _l, right), (_u, left, _r) in zip(spans, spans[1:], strict=False):
        assert right <= left + 0.01
    assert spans[0][1] >= 0.0
    assert spans[-1][2] <= box.width + 0.01


def test_a_wide_separator_has_room_too(qapp: Any) -> None:
    spans = _spans(_layout("(", ")", "a", "b", sep="\u2225"))
    assert [text for text, _left, _right in spans] == ["(", "a", "\u2225", "b", ")"]
    for (_t, _l, right), (_u, left, _r) in zip(spans, spans[1:], strict=False):
        assert right <= left + 0.01


def test_stretched_brackets_keep_their_width(qapp: Any) -> None:
    box = _layout("(", ")", FRACTION)
    brackets = [op.path.boundingRect() for op in box.render_ops if isinstance(op, RenderPath)]
    left, right = min(r.left() for r in brackets), max(r.right() for r in brackets)
    assert left == pytest.approx(0.0, abs=0.01)
    assert right == pytest.approx(box.width, abs=0.01)


def test_a_missing_delimiter_leaves_the_room_it_did(qapp: Any) -> None:
    assert _spans(_layout("", ")", "5"))[0][1] == pytest.approx(6.0)
