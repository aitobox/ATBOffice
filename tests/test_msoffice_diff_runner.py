# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Office diff scoring against MS Office 2010 captures (Epic #644, issue #656).

The page (Word) or slide (PowerPoint) is found in each capture on its own, and Excel's
gridlines are not counted as content.
"""

from __future__ import annotations

from scripts.office_diff.comparator import (
    _crop_desk_framed_canvas,
    _RgbGrid,
    build_foreground_mask,
    drop_gridline_ink,
)

DESK = (171, 171, 171)
PAPER = (255, 255, 255)
INK = (0, 0, 0)


def _framed(size: int, page_x: int, page_y: int, page: int) -> _RgbGrid:
    """A grey desk with a white page at (page_x, page_y) and a black mark 30 px inside it."""
    data = bytearray()
    for y in range(size):
        for x in range(size):
            inside = page_x <= x < page_x + page and page_y <= y < page_y + page
            mark = inside and 30 <= x - page_x < 40 and 30 <= y - page_y < 40
            data.extend(INK if mark else PAPER if inside else DESK)
    return _RgbGrid(size, size, bytes(data))


def _first_ink(grid: _RgbGrid) -> tuple[int, int]:
    for y in range(grid.height):
        for x in range(grid.width):
            i = (y * grid.width + x) * 3
            if grid.data[i : i + 3] == bytes(INK):
                return x, y
    raise AssertionError("no ink")


def test_pages_at_different_offsets_are_cropped_on_their_own() -> None:
    # Word's desk margin or PowerPoint's zoom puts the page 30 px apart in the captures
    a = _framed(320, 30, 30, 240)
    b = _framed(320, 60, 55, 240)
    ca, cb = _crop_desk_framed_canvas(a, b, a.crop(0, a.height, 0, 20), b.crop(0, b.height, 0, 20))
    assert (ca.width, ca.height) == (cb.width, cb.height)
    assert ca.width < 320
    assert _first_ink(ca) == _first_ink(cb)


def test_excel_gridlines_are_not_ink_but_text_is() -> None:
    gridline = (212, 212, 212)
    text = (30, 30, 30)
    fill = (255, 199, 206)
    pixels = [PAPER, gridline, text, fill]
    grid = _RgbGrid(len(pixels), 1, b"".join(bytes(p) for p in pixels))
    mask = build_foreground_mask(grid, PAPER, tolerance=35)
    assert mask == [[False, True, True, True]]
    assert drop_gridline_ink(grid, mask) == [[False, False, True, True]]
