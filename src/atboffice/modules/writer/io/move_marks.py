# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Tracked moves in a finished story part.

Word shows a move when text in ``w:moveFrom`` and text in ``w:moveTo`` each stand in a
range (``w:moveFromRangeStart`` .. ``End`` and the ``moveTo`` pair), and both ranges have
the same ``w:name``. Edits can leave one half behind: a side that was accepted, a copy, a
range without text. Such a half is written as the plain insertion or deletion it now is,
so that the file never holds half a move.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from atboffice.vfs import etree as ET

NS_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
SIDES = ("moveFrom", "moveTo")
_PLAIN = {"moveFrom": "del", "moveTo": "ins"}
_DELETED_TEXT = {"t": "delText", "instrText": "delInstrText"}


def _w(tag: str) -> str:
    return f"{{{NS_W}}}{tag}"


_STARTS = {_w(f"{side}RangeStart"): side for side in SIDES}
_ENDS = {_w(f"{side}RangeEnd"): side for side in SIDES}
_MOVES = {_w(side): side for side in SIDES}


@dataclass
class _Range:
    side: str
    start: Any
    end: Any = None
    moved: list[Any] = field(default_factory=list)


def _ranges(root: Any) -> tuple[list[_Range], list[Any]]:
    """The ranges below ``root`` with the moves in them, and the end marks of no range."""
    ranges: list[_Range] = []
    running: list[_Range] = []
    stray: list[Any] = []

    def visit(el: Any) -> None:
        if el.tag in _STARTS:
            running.append(_Range(_STARTS[el.tag], el))
            ranges.append(running[-1])
        elif el.tag in _ENDS:
            side, key = _ENDS[el.tag], el.get(_w("id"))
            match = [r for r in running if r.side == side and r.start.get(_w("id")) == key]
            if match:
                match[-1].end = el
                running.remove(match[-1])
            else:
                stray.append(el)
        elif el.tag in _MOVES and el.getparent().tag != _w("rPr"):
            for found in running:
                if found.side == _MOVES[el.tag]:
                    found.moved.append(el)
        if el.tag != _w("p"):
            for child in el:
                visit(child)
            return
        # The paragraph mark is stated in front, but it is the end of the paragraph.
        before, known = list(running), len(ranges)
        for child in el:
            visit(child)
        for mark in el.iterfind(f"{_w('pPr')}/{_w('rPr')}/*"):
            for found in (*before, *ranges[known:]):
                if found.side == _MOVES.get(mark.tag):
                    found.moved.append(mark)

    visit(root)
    return ranges, stray


def _make_plain(move: Any) -> None:
    side = _MOVES[move.tag]
    move.tag = _w(_PLAIN[side])
    if side == "moveFrom":
        for run in move.iterfind(_w("r")):
            for child in run:
                name = ET.QName(child.tag).localname if isinstance(child.tag, str) else ""
                if name in _DELETED_TEXT:
                    child.tag = _w(_DELETED_TEXT[name])


def finish_moves(root: Any, new_id: Callable[[], str]) -> None:
    """Keep the whole moves of a story part, number their ranges, make the rest plain."""
    if next(root.iter(*_STARTS, *_ENDS, *_MOVES), None) is None:
        return
    ranges, stray = _ranges(root)
    named: dict[str, dict[str, _Range]] = {}
    for found in ranges:
        name = found.start.get(_w("name"))
        if name and found.end is not None and found.moved:
            named.setdefault(name, {}).setdefault(found.side, found)
    whole = [r for sides in named.values() if len(sides) == 2 for r in sides.values()]
    kept = {id(r) for r in whole}
    moved = {el for r in whole for el in r.moved}

    for found in whole:
        number = new_id()
        found.start.set(_w("id"), number)
        found.end.set(_w("id"), number)
    for found in ranges:
        if id(found) not in kept:
            stray += [found.start, *([found.end] if found.end is not None else [])]
    for mark in stray:
        mark.getparent().remove(mark)
    for move in list(root.iter(*_MOVES)):
        if move not in moved:
            _make_plain(move)
