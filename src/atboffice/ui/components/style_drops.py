# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Line weight, dash, arrow and shadow drop-downs of the classic toolbars.

The Drawing and Picture toolbars of the three editors offer what Shape Outline and Shape
Effects do on the ribbon, from the same lists and through the same commands. Every choice
is an action of its own, so that it can be searched for and scripted, and so is every
drop-down: its action applies the choice last made from it.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from PySide6.QtWidgets import QMenu, QWidget

from atboffice.core.action_registry import ActionRegistry
from atboffice.core.i18n import safe_tr
from atboffice.drawing.object_styles import (
    ARROWS,
    DASHES,
    EFFECTS,
    LINE_WEIGHTS,
    NO_SHADOW,
    dash_of,
)
from atboffice.ui.components.object_menus import NONE, ObjectLook


@dataclass(frozen=True)
class StyleChoice:
    """One entry of a drop-down: its action, its Chinese label and what it changes.

    ``name`` is ``line_width``, ``line_dash``, ``arrows`` or ``effect``.
    """

    aid: str
    label: str
    name: str
    value: Any

    def in_use(self, look: ObjectLook) -> bool:
        if self.name == "effect":
            return look.shadow is False if self.value == NO_SHADOW else look.effect == self.value
        if self.name == "arrows":
            return bool(look.is_line) and look.arrows == self.value
        if look.line is None or look.line == NONE:
            return False
        now = dash_of(look.line_dash) if self.name == "line_dash" else look.line_width
        return bool(now == self.value)


@dataclass(frozen=True)
class StyleDrop:
    """A drop-down: its action, its Chinese label, and the action it starts out with."""

    aid: str
    label: str
    first: str
    choices: tuple[StyleChoice, ...]

    @property
    def items(self) -> list[Any]:
        """The entries for a toolbar builder: action, label, enabled, checkable."""
        return [(choice.aid, choice.label, True, True) for choice in self.choices]


def _weights(prefix: str) -> tuple[StyleChoice, ...]:
    """``draw_weight_075`` is 0.75 pt and ``draw_weight_30`` is 3 pt."""
    return tuple(
        StyleChoice(
            f"{prefix}_weight_{(f'{w:g}' if w % 1 else f'{w:.1f}').replace('.', '')}",
            f"{w:g} 磅",
            "line_width",
            w,
        )
        for w in LINE_WEIGHTS
    )


#: The Drawing toolbar's drop-downs, in order.
DRAWING_DROPS = (
    StyleDrop("draw_line_style", "线型", "draw_weight_075", _weights("draw")),
    StyleDrop(
        "draw_dash_style",
        "虚线线型",
        "draw_dash_dash",
        tuple(
            StyleChoice(f"draw_dash_{key.lower()}", label, "line_dash", key)
            for key, label in DASHES.items()
        ),
    ),
    StyleDrop(
        "draw_arrow_style",
        "箭头样式",
        "draw_arrow_end",
        tuple(
            StyleChoice(f"draw_arrow_{key}", label, "arrows", key)
            for key, (label, _start, _end) in ARROWS.items()
        ),
    ),
    StyleDrop(
        "draw_shadow_style",
        "阴影样式",
        "draw_shadow_bottom_right",
        (
            StyleChoice("draw_shadow_none", "无阴影", "effect", NO_SHADOW),
            *(
                StyleChoice(f"draw_{key}", label, "effect", key)
                for key, (label, shadow, _glow) in EFFECTS.items()
                if shadow is not None
            ),
        ),
    ),
)
#: The Picture toolbar's drop-down.
PICTURE_DROP = StyleDrop("pic_line_style", "线条样式", "pic_weight_075", _weights("pic"))


def style_handlers(
    drops: Iterable[StyleDrop],
    look: Callable[[], ObjectLook],
    apply: Callable[..., Any],
    hint: Callable[[str], Any],
) -> dict[str, Callable[[], Any]]:
    """What the actions of ``drops`` do: ``apply`` a choice to the selected objects.

    ``hint`` shows a message when there is no line among them to put arrowheads on.
    """
    handlers: dict[str, Callable[[], Any]] = {}

    def add(drop: StyleDrop) -> None:
        by_aid = {choice.aid: choice for choice in drop.choices}
        last = drop.first

        def run(aid: str) -> Any:
            nonlocal last
            last = aid
            choice, now = by_aid[aid], look()
            if choice.name == "arrows" and not now.is_line and now != ObjectLook():
                return hint(safe_tr("箭头样式仅适用于线条和连接符"))
            return apply(**{choice.name: choice.value})

        for aid in by_aid:
            handlers[aid] = lambda a=aid: run(a)
        handlers[drop.aid] = lambda: run(last)

    for drop in drops:
        add(drop)
    return handlers


def check_in_use(
    toolbar: QWidget,
    registry: ActionRegistry,
    drops: Iterable[StyleDrop],
    look: Callable[[], ObjectLook],
) -> None:
    """Check what the selected object has now whenever a drop-down of ``toolbar`` opens."""

    def sync(drop: StyleDrop) -> None:
        now = look()
        for choice in drop.choices:
            registry.set_checked(choice.aid, choice.in_use(now))

    by_aid = {drop.aid: drop for drop in drops}
    for menu in toolbar.findChildren(QMenu):
        drop = by_aid.get(menu.property("drop_aid") or "")
        if drop is not None:
            menu.aboutToShow.connect(lambda d=drop: sync(d))


__all__ = [
    "DRAWING_DROPS",
    "PICTURE_DROP",
    "StyleChoice",
    "StyleDrop",
    "check_in_use",
    "style_handlers",
]
