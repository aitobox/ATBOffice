# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Theme effects: the shadow a design gives shapes that follow its effect styles (#805).

A theme has three effect styles (subtle, moderate, intense). A shape names one with
``effectRef idx`` (:attr:`Shape.effect_ref`), so changing the design's set changes
every such shape at once.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from atboffice.modules.presentation.models.shape import Shadow

if TYPE_CHECKING:
    from atboffice.modules.presentation.models.designs import DesignTemplate
    from atboffice.modules.presentation.models.shape import Shape


def _set(angle: float, *rows: tuple[float, float, float]) -> list[dict[str, Any] | None]:
    """Three styles from ``(blur, distance, opacity)`` rows, falling towards ``angle``."""
    return [Shadow(blur=b, dist=d, alpha=a, angle=angle).to_dict() for b, d, a in rows]


#: key -> (Chinese name, the subtle, moderate and intense style)
THEME_EFFECTS: dict[str, tuple[str, list[dict[str, Any] | None]]] = {
    "none": ("无效果", [None, None, None]),
    "subtle": ("细微投影", _set(90.0, (2.0, 1.0, 0.25), (3.0, 1.5, 0.35), (4.0, 2.0, 0.4))),
    "soft": ("柔和投影", _set(90.0, (6.0, 2.0, 0.3), (9.0, 3.0, 0.35), (12.0, 4.0, 0.4))),
    "offset": ("斜向投影", _set(45.0, (3.0, 3.0, 0.4), (4.0, 4.5, 0.45), (5.0, 6.0, 0.5))),
    "floating": ("悬浮", _set(90.0, (10.0, 6.0, 0.25), (14.0, 9.0, 0.3), (18.0, 12.0, 0.35))),
    "hard": ("硬边投影", _set(45.0, (0.0, 2.0, 0.5), (0.0, 3.0, 0.55), (0.0, 4.0, 0.6))),
}


def theme_shadow(design: DesignTemplate | None, shape: Shape) -> Shadow | None:
    """The shadow to draw for ``shape``: its own, or the one its effect style gives it."""
    if shape.shadow is not None or design is None:
        return shape.shadow
    ref = int(getattr(shape, "effect_ref", 0) or 0)
    styles = design.effects
    return Shadow.from_dict(styles[ref - 1]) if 1 <= ref <= len(styles) else None


def current_effects_key(design: DesignTemplate | None) -> str | None:
    """Which of :data:`THEME_EFFECTS` the design uses, or None for the file's own."""
    styles = (design.effects if design is not None else None) or [None, None, None]
    return next((key for key, (_name, rows) in THEME_EFFECTS.items() if rows == styles), None)


__all__ = ["THEME_EFFECTS", "current_effects_key", "theme_shadow"]
