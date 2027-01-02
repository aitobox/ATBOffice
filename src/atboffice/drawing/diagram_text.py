# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Where the text of a SmartArt shape stands inside the shape (``dsp:txXfrm``)."""

from __future__ import annotations

Box = tuple[float, float, float, float]  # x, y, width, height
Insets = tuple[float, float, float, float]  # left, top, right, bottom


def is_half_turn(rotation: float) -> bool:
    """True for text or a shape turned upside down, in degrees."""
    return round(rotation) % 360 == 180


def is_turned_level(shape_rotation: float, text_rotation: float) -> bool:
    """True when text is turned back just as far as its shape is turned, in degrees.

    Quarter and half turns do not count: :func:`diagram_text_frame` and
    :func:`is_half_turn` deal with those.
    """
    if round(text_rotation) % 90 == 0:
        return False
    off = (shape_rotation + text_rotation) % 360.0
    return min(off, 360.0 - off) < 0.5


def diagram_text_frame(shape: Box, text: Box, rotation: float) -> tuple[str | None, Insets]:
    """Text direction and extra insets that put ``text`` inside ``shape``.

    ``rotation`` (degrees) turns the text against its shape: Office turns a trapezoid on
    its side and its text back, so that the text still reads level. A quarter turn is the
    ``vert`` or ``vert270`` text direction, and the insets are those of the turned box.
    Any other angle keeps the shape's direction (None); there is no text direction for text
    turned half round (:func:`is_half_turn`), so the caller turns that itself.
    """
    x, y, w, h = shape
    tx, ty, tw, th = text
    direction = {90: "vert", 270: "vert270"}.get(round(rotation) % 360)
    if direction is not None:
        # The turned box has the shape's centre, with its width and height swapped.
        x, y, w, h = x + (w - h) / 2.0, y + (h - w) / 2.0, h, w
    return direction, (
        max(0.0, tx - x),
        max(0.0, ty - y),
        max(0.0, (x + w) - (tx + tw)),
        max(0.0, (y + h) - (ty + th)),
    )
