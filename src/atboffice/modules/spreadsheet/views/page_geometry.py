# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Cell positions in Page Layout view, where the sheet is cut into sheets of paper.

Each page shows its cells inside its own margins, so the first column of the second page
starts well right of the last column of the first one. ``PagedGeometry`` stands in for
the sheet's own geometry: sizes are the sheet's, positions skip the paper between pages.
"""

from __future__ import annotations

import math
from bisect import bisect_left, bisect_right
from collections.abc import Callable
from typing import Any


def _position_of(sizes: dict[int, int], hidden: set[int], default: int) -> Callable[[int], int]:
    """A quick ``row_pos`` or ``col_pos``: the sheet's own adds up every custom size."""
    lines = sorted({*sizes, *hidden})
    extra = [0]
    for line in lines:
        size = 0 if line in hidden else sizes[line]
        extra.append(extra[-1] + size - default)
    return lambda line: line * default + extra[bisect_left(lines, line)]


class PagedAxis:
    """The rows or the columns of a sheet, split into pages.

    Args:
        bounds: First line of each printed page, and the line after the last one.
        avail: Printable length of a page.
        lead: Margins and gutter between the cells of two full pages.
        size: Length of a line.
        pos: Position of a line without pages.
        find: Line at a position without pages.
        default: Length of a line without a length of its own.
        last_custom: Last line with a length of its own (-1 for none).
        limit: Number of lines.
    """

    def __init__(
        self,
        bounds: list[int],
        avail: float,
        lead: int,
        size: Callable[[int], int],
        pos: Callable[[int], int],
        find: Callable[[int], int],
        default: int,
        last_custom: int,
        limit: int,
    ) -> None:
        self.printed = max(1, len(bounds) - 1)
        self.limit = limit
        self.lead = lead
        self._pos = pos
        self._find = find
        page_len = math.floor(avail)
        starts, shifts = [bounds[0]], [0]

        def turn(end: int, used: int) -> None:
            starts.append(end)
            shifts.append(shifts[-1] + max(0, page_len - used) + lead)

        for start, end in zip(bounds, bounds[1:], strict=False):
            turn(end, pos(end) - pos(start))
        # Blank pages, one by one while lines have lengths of their own...
        line = starts[-1]
        while line < limit and (line <= last_custom or default <= 0):
            used, start = 0, line
            while line < limit and (line == start or used + size(line) <= avail):
                used += size(line)
                line += 1
            turn(line, used)
        self.starts, self.shifts = starts, shifts
        self.first_px = [pos(s) + d for s, d in zip(starts, shifts, strict=True)]
        # ...and all alike from there on.
        self._per_page = max(1, math.floor(avail / default)) if default > 0 else limit
        self._step = max(0, page_len - self._per_page * max(0, default)) + lead
        self._pitch = self._per_page * max(0, default) + self._step

    def _page(self, line: int) -> tuple[int, int, int]:
        """(page number, first line, shift) of the page that holds ``line``."""
        k = max(0, bisect_right(self.starts, line) - 1)
        if k < len(self.starts) - 1:
            return k, self.starts[k], self.shifts[k]
        more = max(0, line - self.starts[-1]) // self._per_page
        return (
            k + more,
            self.starts[-1] + more * self._per_page,
            self.shifts[-1] + more * self._step,
        )

    def _page_at(self, px: int) -> tuple[int, int, int]:
        """(first line, line after the last, shift) of the page at view position ``px``."""
        k = max(0, bisect_right(self.first_px, px) - 1)
        if k < len(self.starts) - 1:
            return self.starts[k], self.starts[k + 1], self.shifts[k]
        more = (px - self.first_px[-1]) // self._pitch if self._pitch > 0 else 0
        start = self.starts[-1] + max(0, more) * self._per_page
        return start, start + self._per_page, self.shifts[-1] + max(0, more) * self._step

    def position(self, line: int) -> int:
        """Where ``line`` starts."""
        return self._pos(line) + self.shift(line)

    def shift(self, line: int) -> int:
        """How much further on ``line`` is than without pages."""
        return self._page(line)[2]

    def shift_at(self, px: int) -> int:
        """The shift of the page at view position ``px``."""
        return self._page_at(px)[2]

    def line_at(self, px: int) -> int:
        """The line at view position ``px``; between two pages, the last one of the first."""
        start, end, shift = self._page_at(px)
        line = self._find(px - shift)
        return max(0, min(line, end - 1, self.limit - 1))

    def pages(self, first: int, last: int) -> list[tuple[int, int, int]]:
        """(page number, first line, line after the last) of the pages with these lines."""
        out: list[tuple[int, int, int]] = []
        line = max(first, self.starts[0])
        while line <= last and line < self.limit:
            number, start, _shift = self._page(line)
            end = (
                self.starts[number + 1]
                if number + 1 < len(self.starts)
                else min(self.limit, start + self._per_page)
            )
            out.append((number, start, end))
            line = end
        return out


class PagedGeometry:
    """A sheet's geometry with the positions of Page Layout view.

    Everything but positions is the sheet's own geometry, for reading and for writing.
    """

    _OWN = frozenset({"base", "rows", "cols", "avail"})

    def __init__(self, base: Any, rows: PagedAxis, cols: PagedAxis) -> None:
        self.base = base
        self.rows = rows
        self.cols = cols

    def __getattr__(self, name: str) -> Any:
        if name in PagedGeometry._OWN:
            raise AttributeError(name)
        return getattr(self.base, name)

    def __setattr__(self, name: str, value: Any) -> None:
        if name in self._OWN:
            object.__setattr__(self, name, value)
        else:
            setattr(self.base, name, value)

    def row_pos(self, r: int) -> int:
        return self.rows.position(r)

    def col_pos(self, c: int) -> int:
        return self.cols.position(c)

    def row_end(self, r: int) -> int:
        return self.row_pos(r) + int(self.base.row_size(r))

    def col_end(self, c: int) -> int:
        return self.col_pos(c) + int(self.base.col_size(c))

    def find_row_at(self, y: int) -> int:
        return self.rows.line_at(y)

    def find_col_at(self, x: int) -> int:
        return self.cols.line_at(x)

    def to_view(self, x: int, y: int) -> tuple[int, int]:
        """The view position of a point given in the sheet's own pixels (an object's corner)."""
        return (
            x + self.cols.shift(self.base.find_col_at(x)),
            y + self.rows.shift(self.base.find_row_at(y)),
        )

    def to_sheet(self, x: int, y: int) -> tuple[int, int]:
        """The sheet's own pixels of a view position."""
        return x - self.cols.shift_at(x), y - self.rows.shift_at(y)


def paged_geometry(
    base: Any,
    rows: list[int],
    cols: list[int],
    avail: tuple[float, float],
    lead: tuple[int, int],
) -> PagedGeometry:
    """``base`` cut into pages: ``avail`` and ``lead`` are (width, height) of the printable
    area and of the paper between the cells of neighbouring pages."""
    last_row = max([-1, *base.custom_row_heights, *base.hidden_rows])
    last_col = max([-1, *base.custom_col_widths, *base.hidden_cols])
    return PagedGeometry(
        base,
        PagedAxis(
            rows,
            avail[1],
            lead[1],
            base.row_size,
            _position_of(base.custom_row_heights, base.hidden_rows, base.default_row_height),
            base.find_row_at,
            base.default_row_height,
            last_row,
            base.max_rows,
        ),
        PagedAxis(
            cols,
            avail[0],
            lead[0],
            base.col_size,
            _position_of(base.custom_col_widths, base.hidden_cols, base.default_col_width),
            base.find_col_at,
            base.default_col_width,
            last_col,
            base.max_cols,
        ),
    )
