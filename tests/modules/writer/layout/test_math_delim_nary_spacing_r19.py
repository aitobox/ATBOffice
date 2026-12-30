# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Room beside stretched brackets, and above and below the limits of sums (#1301)."""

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
from atboffice.utils.font_metrics import compute_font_metrics

SIZE = 12.0


def _r(text: str) -> str:
    return f"<m:r><m:t>{text}</m:t></m:r>"


TALL = f"<m:f><m:num>{_r('n')}</m:num><m:den>{_r('k')}</m:den></m:f>"


def _layout(xml: str, size: float = SIZE) -> MathLayoutBox:
    item = parse_omml(f"<m:oMath>{xml}</m:oMath>")
    item.font_size = size
    return layout_math_item(item)


def _bracketed(inner: str, beg: str = "(", end: str = ")") -> str:
    return (
        f'<m:d><m:dPr><m:begChr m:val="{beg}"/><m:endChr m:val="{end}"/></m:dPr>'
        f"<m:e>{inner}</m:e></m:d>"
    )


def _text(box: MathLayoutBox, text: str) -> RenderText:
    return next(op for op in box.render_ops if isinstance(op, RenderText) and op.text == text)


@pytest.mark.parametrize(("beg", "end"), [("(", ")"), ("[", "]"), ("{", "}")])
def test_a_stretched_bracket_keeps_off_its_neighbours(qapp: Any, beg: str, end: str) -> None:
    box = _layout(_r("y") + _bracketed(TALL, beg, end) + _r("x"))
    before, tall, _after = box.children
    left, right = (
        op.path.boundingRect()
        for op in box.render_ops
        if isinstance(op, RenderPath) and op.path.boundingRect().height() > SIZE
    )
    margin = SIZE * 0.12
    assert left.left() == pytest.approx(before.x + before.width + margin)
    assert _text(box, "x").x == pytest.approx(right.right() + margin)
    # Alone it is as wide as ever, so nothing moves where no one is beside it.
    assert tall.width == pytest.approx(_layout(_bracketed(TALL, beg, end)).width)


@pytest.mark.parametrize("place", ["undOvr", "subSup"])
def test_a_bracket_that_ends_a_sum_does_too(qapp: Any, place: str) -> None:
    """The binomial of the file the issue names: the bracket is in the sum, ``x`` after it."""
    summed = _sum("k", "n", place).replace(_r("a"), _bracketed(TALL))
    box = _layout(summed + _r("x"))
    right = max(
        op.path.boundingRect().right() for op in box.render_ops if isinstance(op, RenderPath)
    )
    assert _text(box, "x").x == pytest.approx(right + SIZE * 0.12)


def test_brackets_drawn_as_characters_have_no_more_room(qapp: Any) -> None:
    box = _layout(_bracketed(_r("n")) + _r("x"))
    end = _text(box, ")")
    close = end.x + measure_text_width(")", end.font_size, end.font_family)
    assert _text(box, "x").x == pytest.approx(close, abs=0.01)


def _sum(sub: str, sup: str, place: str = "undOvr") -> str:
    hidden = "".join(
        f'<m:{tag}Hide m:val="1"/>' for tag, value in (("sub", sub), ("sup", sup)) if not value
    )
    return (
        f'<m:nary><m:naryPr><m:chr m:val="\u2211"/><m:limLoc m:val="{place}"/>{hidden}</m:naryPr>'
        f"<m:sub>{_r(sub) if sub else ''}</m:sub><m:sup>{_r(sup) if sup else ''}</m:sup>"
        f"<m:e>{_r('a')}</m:e></m:nary>"
    )


@pytest.mark.parametrize("size", [8.0, 12.0, 24.0])
def test_limits_keep_off_the_next_lines(qapp: Any, size: float) -> None:
    box = _layout(_sum("k", "n"), size)
    (nary,) = box.children
    sup, sub, _base = nary.children
    clear = max(3.0, size * 0.25)
    symbol = _text(box, "\u2211")
    ascent, descent = compute_font_metrics(symbol.font_size, symbol.font_family)
    assert nary.ascent == pytest.approx(ascent + sup.height + 2.0 + clear)
    assert nary.descent == pytest.approx(descent + sub.height + 2.0 + clear)
    assert box.height == pytest.approx(nary.height)


def test_only_limits_ask_for_it(qapp: Any) -> None:
    bare, below = _layout(_sum("", "")), _layout(_sum("k", ""))
    assert below.ascent == pytest.approx(bare.ascent)
    beside = _layout(_sum("k", "n", "subSup"))
    assert beside.height == pytest.approx(_layout(_sum("", "", "subSup")).height)
