# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Picture adjustments and object shadows as stored on the model (#514, #704).

Brightness and contrast are in ``[-1, 1]`` (0 = unchanged); the colour mode is
``auto``, ``gray``, ``bw`` or ``washout``. Painting applies them to pixels in
``views.picture_effects``; DOCX IO writes them as DrawingML. Both read them here,
so the IO layer needs nothing from the views.
"""

from __future__ import annotations

from typing import Any

DEFAULT_SHADOW: dict[str, Any] = {
    "blur": 2.0,
    "dist": 4.0,
    "alpha": 0.35,
    "color": "#000000",
    "angle": 45.0,
}


def color_mode(item: Any) -> str:
    """Effective colour mode of a picture: ``auto``, ``gray``, ``bw`` or ``washout``."""
    raw = getattr(item, "raw_data", None)
    mode = raw.get("color_mode") if isinstance(raw, dict) else None
    if mode in ("gray", "bw", "washout", "auto"):
        return str(mode)
    if getattr(item, "bw", False):
        return "bw"
    if getattr(item, "washout", False):
        return "washout"
    if getattr(item, "grayscale", False):
        return "gray"
    return "auto"


#: ``raw_data`` keys: the picture before its pixels were changed, as ``{"bytes", "ext"}``,
#: and what was done to them (#897).
PICTURE_SOURCE_KEY = "picture_source"
PICTURE_EFFECTS_KEY = "picture_effects"


def picture_effects(item: Any) -> dict[str, Any]:
    """``{"effect": artistic effect or "", "background": True when it was removed}``."""
    raw = getattr(item, "raw_data", None)
    stored = raw.get(PICTURE_EFFECTS_KEY) if isinstance(raw, dict) else None
    return {"effect": "", "background": False, **(stored or {})}


def shadow_spec(item: Any) -> dict[str, Any] | None:
    """The drop shadow of an object, or None when it has none."""
    raw = getattr(item, "raw_data", None)
    spec = raw.get("shadow") if isinstance(raw, dict) else None
    if isinstance(spec, dict):
        return {**DEFAULT_SHADOW, **spec}
    if getattr(item, "shadow", False):
        return dict(DEFAULT_SHADOW)
    return None


def picture_adjustments(item: Any) -> tuple[float, float, str]:
    """``(brightness, contrast, mode)`` to apply to the picture's pixels."""
    return (
        float(getattr(item, "brightness", 0.0) or 0.0),
        float(getattr(item, "contrast", 0.0) or 0.0),
        color_mode(item),
    )


def saved_luminance(item: Any) -> tuple[float, float]:
    """``(brightness, contrast)`` as DrawingML states them; washout is a luminance there."""
    bright, contrast, mode = picture_adjustments(item)
    if mode == "washout":
        bright, contrast = bright + 0.7, contrast - 0.7
    return max(-1.0, min(1.0, bright)), max(-1.0, min(1.0, contrast))


def has_adjustments(item: Any) -> bool:
    b, c, mode = picture_adjustments(item)
    return abs(b) > 1e-6 or abs(c) > 1e-6 or mode != "auto"
