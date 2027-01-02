# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Breaks an inline equation that is wider than a line (#1387).

As in Word it breaks after an operator. Where none fits it starts on a line of its own, and there
it breaks after any character. The equation in the document stays whole: the lines show items
that are made for the layout only.
"""

from __future__ import annotations

import dataclasses
import unicodedata
from bisect import bisect_right
from collections.abc import Iterator

from atboffice.modules.writer.layout.math_layout import (
    _BINARY_OPS,
    _RELATION_OPS,
    RenderText,
    layout_math_item,
    layout_sequence,
)
from atboffice.modules.writer.layout.portions import Portion
from atboffice.modules.writer.models.omml import MathNode, MathRun, OfficeMathItem

#: Ends before the character of this number in the node of that number.
_Cut = tuple[int, int]


def _is_operator(ch: str, before: str | None) -> bool:
    """Whether ``ch`` stands between two operands; ``before`` is what it follows, if anything."""
    if before is None or before in "([{,;〖" or before in _RELATION_OPS | _BINARY_OPS:
        return False  # a sign
    if ch in _RELATION_OPS | _BINARY_OPS:
        return True
    return unicodedata.category(ch) == "Sm" and ("←" <= ch <= "⇿" or "∼" <= ch <= "⋿")


def _cuts(nodes: list[MathNode]) -> Iterator[tuple[_Cut, bool]]:
    """Where a formula may end a line, and whether that is after an operator."""
    before: str | None = None
    for i, node in enumerate(nodes):
        if not isinstance(node, MathRun):
            before = "x"  # an operand
            yield (i + 1, 0), False
            continue
        text = node.text or ""
        for k, ch in enumerate(text, 1):
            if ch.isspace():
                continue
            operator = _is_operator(ch, before)
            before = ch
            if k == len(text):
                yield (i + 1, 0), operator
            elif not unicodedata.combining(text[k]):
                yield (i, k), operator


def _divided(nodes: list[MathNode], cut: _Cut) -> tuple[list[MathNode], list[MathNode]]:
    """What is before and after ``cut``; a line does not begin with spaces."""
    i, k = cut
    head, tail = list(nodes[:i]), list(nodes[i:])
    if k:
        run = tail[0]
        assert isinstance(run, MathRun)
        head.append(dataclasses.replace(run, text=run.text[:k]))
        tail[0] = dataclasses.replace(run, text=run.text[k:])
    while tail and isinstance(tail[0], MathRun):
        rest = (tail[0].text or "").lstrip()
        if rest:
            tail[0] = dataclasses.replace(tail[0], text=rest)
            break
        tail.pop(0)
    return head, tail


def _piece(whole: OfficeMathItem, nodes: list[MathNode]) -> OfficeMathItem:
    """Some of the nodes of ``whole`` as a formula that looks the same."""
    return OfficeMathItem(
        nodes, display=whole.display, jc=whole.jc, font_size=whole.font_size, r_pr=whole.r_pr
    )


def _part(portion: Portion, nodes: list[MathNode], length: int) -> Portion:
    item = _piece(portion.data, nodes)
    layout_math_item(item, portion.font_size, portion.font_family)
    return dataclasses.replace(
        portion,
        width=item.width,
        ascent=item.ascent,
        descent=item.descent,
        length=length,
        data=item,
    )


def split_math(portion: Portion, room: float, *, anywhere: bool) -> tuple[Portion, Portion] | None:
    """``portion`` as one of at most ``room`` points and the rest, None if it cannot be broken.

    Without ``anywhere`` it breaks after operators only. The first part has no length of its own:
    the caret goes around the equation as a whole, which its last part stands for.
    """
    nodes = portion.data.nodes
    cuts = [(cut, op) for cut, op in _cuts(nodes) if _divided(nodes, cut)[1]]
    size = portion.data.font_size or portion.font_size

    def width(cut: _Cut) -> float:
        return layout_sequence(_divided(nodes, cut)[0], size, portion.font_family).width

    operators = [cut for cut, operator in cuts if operator]
    fitting = bisect_right(operators, room, key=width)
    if fitting:
        found = operators[fitting - 1]
    elif anywhere and cuts:
        every = [cut for cut, _operator in cuts]
        found = every[max(0, bisect_right(every, room, key=width) - 1)]
    else:
        return None
    head, tail = _divided(nodes, found)
    return _part(portion, head, 0), _part(portion, tail, portion.length)


def _space_before(item: OfficeMathItem) -> float:
    """The room a laid out formula leaves before the operator it begins with."""
    ops = [op.x for op in item.layout_box.render_ops if isinstance(op, RenderText)]
    return min(ops, default=0.0)


def split_display(item: OfficeMathItem, room: float, font_size: float) -> list[OfficeMathItem]:
    """A displayed equation as lines of at most ``room`` points, laid out (#1394).

    Office breaks these before an operator, which then begins the next line. Where it has
    none that helps, the line stays too wide. The item itself is returned if it fits.
    """
    family = "Cambria Math"
    lines = []
    rest = item
    while layout_math_item(rest, font_size, family).width > room + 0.5:
        space = _space_before(rest) if lines else 0.0
        if rest.width - space <= room + 0.5:
            break
        cuts = []
        for (i, k), operator in _cuts(rest.nodes):
            if operator:  # the cut is after it, at the end of its node or within
                i, k = (i, k) if k else (i - 1, len(rest.nodes[i - 1].text))
                cuts.append((i, k - 1))
        fitting = [
            cut
            for cut in cuts
            if layout_sequence(_divided(rest.nodes, cut)[0], font_size, family).width
            <= room + space
        ]
        if not cuts:
            break
        head, tail = _divided(rest.nodes, fitting[-1] if fitting else cuts[0])
        first, rest = _piece(item, head), _piece(item, tail)
        layout_math_item(first, font_size, family)
        lines.append(first)
    lines.append(rest)
    for line in lines[1:]:  # no space before the operator at the start of a line
        box, space = line.layout_box, _space_before(line)
        box.offset(-space, 0.0)
        box.width -= space
        line.width = box.width
    return lines


__all__ = ["split_display", "split_math"]
