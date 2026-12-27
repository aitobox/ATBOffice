# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Borders of several parallel lines, such as ``double`` and ``thickThinMediumGap`` (#1137).

Measured in Word 2010: ``w:sz`` is the width of the thick line (of every line in ``double``
and ``triple``), so the border as a whole is wider. The style names the lines from the bottom
up and from right to left: ``thickThin`` has its thin line on top, whatever side it is on.
This module does no drawing and needs no Qt.
"""

from __future__ import annotations

from typing import Any

_THIN = 0.75  # the lines and gaps that do not grow with w:sz, in points


def _widths(style: str, sz: float) -> tuple[float, ...]:
    """Line, gap, line... from top to bottom or from left to right; () for a single line."""
    half = sz / 2.0
    if style == "double":
        return (sz,) * 3
    if style == "triple":
        return (sz,) * 5
    for gap, pair, triple in (
        ("smallgap", (sz, _THIN, _THIN), (_THIN, _THIN, sz, _THIN, _THIN)),
        ("mediumgap", (sz, half, half), (half, half, sz, half, half)),
        ("largegap", (2 * _THIN, sz, _THIN), (_THIN, sz, 2 * _THIN, sz, _THIN)),
    ):
        if style == f"thinthick{gap}":
            return pair
        if style == f"thickthin{gap}":
            return pair[::-1]
        if style == f"thinthickthin{gap}":
            return triple
    return ()


def compound_widths(border: Any) -> tuple[float, ...]:
    """The widths of the lines of ``border`` and the gaps between them, in points."""
    if border is None:
        return ()
    style = str(getattr(border, "val", "") or "").lower()
    return _widths(style, max(0.5, float(getattr(border, "sz", 0.5) or 0.5)))


def border_width(border: Any) -> float:
    """How wide all lines of ``border`` are together, in points."""
    return sum(compound_widths(border)) or float(getattr(border, "sz", 0.0) or 0.0)


def device_bands(widths: tuple[float, ...], scale: float) -> list[tuple[float, float]]:
    """``(start, end)`` of each line about the middle of the border, in whole device units.

    No line and no gap gets lost, however small they are.
    """
    sizes = [max(1, round(w * scale)) for w in widths]
    at = -(sum(sizes) // 2)
    bands = []
    for i, size in enumerate(sizes):
        if i % 2 == 0:
            bands.append((float(at), float(at + size)))
        at += size
    return bands


__all__ = ["border_width", "compound_widths", "device_bands"]
