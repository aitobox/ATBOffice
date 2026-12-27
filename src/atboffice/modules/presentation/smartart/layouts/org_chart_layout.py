# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The Organization Chart: boxes in rows, with assistants beside the line to the row below.

Proportions are those of Office's ``orgChart1``: a box is half as high as wide, and boxes
stand 0.21 of a width apart both ways. Branches are moved together until any two of their
boxes in one row are that far apart, so a short branch may reach over a longer one.

Below the top box, a box with nothing but single boxes under it has them in a column that
hangs from a line along its left side (#1144). ``hierBranch`` can ask for a column on
either side, on both, or for the usual row.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from atboffice.modules.presentation.smartart.item import SmartArtItem
from atboffice.modules.presentation.smartart.layouts.base import node_shape

_ASPECT = 0.5
_GAP = 0.21
_ROW = _ASPECT + _GAP
# A hanging column: how far its boxes stand to the side of theirs, and where its line is.
_HANG = 0.25
_HANG_STEM = 0.4


@dataclass
class _Placed:
    item: SmartArtItem
    x: float  # the middle of the box, in box widths
    row: int


@dataclass
class _Link:
    parent: _Placed
    child: _Placed
    side: int = 0  # of the parent's line the child stands on: -1 left, 1 right; 0 below it
    stem: float = 0.0  # where that line is, from the middle of the parent


@dataclass
class _Branch:
    """A box and everything below it, laid out round the middle of the box."""

    nodes: list[_Placed]
    links: list[_Link] = field(default_factory=list)
    # The leftmost and rightmost edge in each row.
    rows: list[tuple[float, float]] = field(default_factory=lambda: [(-0.5, 0.5)])

    @property
    def root(self) -> _Placed:
        return self.nodes[0]


def _add(into: _Branch, branch: _Branch, dx: float, down: int) -> None:
    """Move ``branch`` and make it part of ``into``."""
    for node in branch.nodes:
        node.x += dx
        node.row += down
    into.nodes += branch.nodes
    into.links += branch.links
    for row, (left, right) in enumerate(branch.rows, start=down):
        if row < len(into.rows):
            was = into.rows[row]
            into.rows[row] = (min(was[0], left + dx), max(was[1], right + dx))
        else:
            into.rows.append((left + dx, right + dx))


def _side_by_side(branches: list[_Branch]) -> list[float]:
    """How far to move each branch so that they stand in order without touching."""
    moves: list[float] = []
    edges: list[float] = []
    for branch in branches:
        move = max((e + _GAP - left for e, (left, _r) in zip(edges, branch.rows)), default=0.0)
        moves.append(move)
        reached = [right + move for _left, right in branch.rows]
        edges = reached + edges[len(reached) :]
    middle = (moves[0] + moves[-1]) / 2.0 if moves else 0.0
    return [move - middle for move in moves]


def _arrangement(item: SmartArtItem, top: bool) -> str:
    """The arrangement of the boxes under ``item``: "std", "l", "r" or "hang"."""
    if item.branch:
        return item.branch
    alone = item.kids and not any(kid.asst or kid.kids for kid in item.kids)
    return "r" if alone and not top else "std"


def _hang(out: _Branch, below: list[_Branch], side: int) -> None:
    """Put ``below`` in a column on one ``side`` of a line down from the box of ``out``."""
    for kid in below:
        out.links.append(_Link(out.root, kid.root, side, -side * _HANG_STEM))
        # Whatever stands under a box of the column stays on its side of the line.
        inner = min((side * edge for row in kid.rows for edge in row), default=0.0)
        dx = side * max(_HANG, _GAP / 2.0 - _HANG_STEM - inner)
        _add(out, kid, dx, len(out.rows))


def _pairs(out: _Branch, kids: list[_Branch]) -> None:
    """Put ``kids`` two and two on both sides of the line down from the box of ``out``."""
    for index in range(0, len(kids), 2):
        down = len(out.rows)
        for side, kid in zip((-1, 1), kids[index : index + 2]):
            if side < 0:
                dx = -_GAP / 2.0 - max(right for _left, right in kid.rows)
            else:
                dx = _GAP / 2.0 - min(left for left, _right in kid.rows)
            out.links.append(_Link(out.root, kid.root, side))
            _add(out, kid, dx, down)
        # Nothing else may stand on the line itself.
        out.rows[down:] = [(min(left, 0.0), max(right, 0.0)) for left, right in out.rows[down:]]


def _branch(item: SmartArtItem, top: bool = False) -> _Branch:
    out = _Branch([_Placed(item, 0.0, 0)])
    root = out.root
    helpers = [_branch(kid) for kid in item.kids if kid.asst]
    below = [_branch(kid) for kid in item.kids if not kid.asst]
    # Assistants come in pairs, one on each side of the line down to the other boxes.
    _pairs(out, helpers)
    arrangement = _arrangement(item, top)
    if arrangement == "hang":
        _pairs(out, below)
        return out
    if arrangement in ("l", "r") and not helpers:
        _hang(out, below, 1 if arrangement == "r" else -1)
        return out
    down = len(out.rows)
    for dx, kid in zip(_side_by_side(below), below):
        out.links.append(_Link(root, kid.root))
        _add(out, kid, dx, down)
    return out


def make_org_chart(items: list[SmartArtItem], box: dict[str, float]) -> list[dict[str, Any]]:
    """Organization Chart."""
    if not items:
        return []
    branches = [_branch(item, top=True) for item in items]
    moves = _side_by_side(branches)
    chart = _Branch([], rows=[])
    for dx, branch in zip(moves, branches):
        _add(chart, branch, dx, 0)

    left = min(row[0] for row in chart.rows)
    across = max(row[1] for row in chart.rows) - left
    down = len(chart.rows) * _ROW - _GAP
    unit = min(box["w"] / across, box["h"] / down)
    x0 = box["x"] + (box["w"] - across * unit) / 2.0 - left * unit
    y0 = box["y"] + (box["h"] - down * unit) / 2.0

    def top(node: _Placed) -> float:
        return y0 + node.row * _ROW * unit

    def boxed(node: _Placed, index: int) -> dict[str, Any]:
        x = x0 + (node.x - 0.5) * unit
        extra = {"level": node.row, "adj": None}
        shape = node_shape(
            node.item, index, count, "rect", x, top(node), unit, _ASPECT * unit, extra
        )
        return shape

    def line(link: _Link) -> dict[str, Any]:
        stem = x0 + (link.parent.x + link.stem) * unit
        start = top(link.parent) + _ASPECT * unit
        end_x, end_y = x0 + link.child.x * unit, top(link.child)
        if link.side:
            end_x -= link.side * unit / 2.0
            end_y += _ASPECT * unit / 2.0
            path = [[stem, start], [stem, end_y], [end_x, end_y]]
        else:
            turn = end_y - _GAP * unit / 2.0
            path = [[stem, start], [stem, turn], [end_x, turn], [end_x, end_y]]
        xs, ys = [p[0] for p in path], [p[1] for p in path]
        return {
            "role": "conn",
            "geom": "path",
            "path": path,
            "x": min(xs),
            "y": min(ys),
            "w": max(0.01, max(xs) - min(xs)),
            "h": max(0.01, max(ys) - min(ys)),
            "rot": 0.0,
            "itemId": link.child.item.id,
            "parentId": link.parent.item.id,
            "across": False,
            # The side of its box the line ends on: 0 top, 1 left, 3 right.
            "childSite": {0: 0, -1: 3, 1: 1}[link.side],
            "level": link.child.row,
            "styleLbl": "parChTrans1D2",
            "colorIdx": 0,
            "colorCnt": 1,
        }

    count = len(chart.nodes)
    lines = {id(link.child): line(link) for link in chart.links}
    out: list[dict[str, Any]] = []
    for index, node in enumerate(chart.nodes):
        if id(node) in lines:
            out.append(lines[id(node)])
        out.append(boxed(node, index))
    return out
