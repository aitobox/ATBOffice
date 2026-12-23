# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``lectern.slide.*``: add, delete, duplicate, move, lay out, hide and restyle slides (#709)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from atboffice.control.commands import CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.modules.presentation.commands._common import (
    invalid,
    lectern,
    make_fill,
    slide_index,
    spec_factory,
)
from atboffice.modules.presentation.commands.session import (
    SCOPE_SLIDE_ORDER,
    SCOPE_SLIDES,
    SCOPE_THEME,
)
from atboffice.modules.presentation.models.designs import DESIGNS, DesignTemplate
from atboffice.modules.presentation.models.layouts import LAYOUT_MAP
from atboffice.modules.presentation.models.slide import create_slide, dup_slide


def _layout_key(key: str, *designs: DesignTemplate) -> str:
    """``key`` when it is a built-in layout or a custom one each of ``designs`` has."""
    if key not in LAYOUT_MAP and not all(d.custom_layout(key) for d in designs):
        custom = [c.key for d in designs for c in d.layouts]
        raise invalid(f"unknown layout {key!r}", layout=key, layouts=sorted(LAYOUT_MAP) + custom)
    return key


@dataclass
class AddSlideParams:
    """A new slide with ``layout``, inserted at ``index`` (after the current slide when omitted)."""

    layout: str = "text"
    index: int | None = None


def add_slide(session: DocumentSession, params: AddSlideParams) -> dict[str, Any]:
    s = lectern(session)
    pres = s.presentation
    layout = _layout_key(params.layout, pres.get_design_for_slide(s.current_slide))
    if params.index is None:
        index = min(s.selection.slide_index + 1, len(pres.slides)) if pres.slides else 0
    else:
        index = slide_index(pres, params.index, allow_end=True)
    current = s.current_slide
    with s.edit(kind="new_slide") as deck:
        slide = create_slide(layout=layout, design=deck.get_design_for_slide(current))
        deck.slides.insert(index, slide)
    s.selection.slide_index = index
    s.selection.shape_ids = []
    return {"slide": index, "slide_id": slide.id, "slides": len(pres.slides)}


@dataclass
class SlidesParams:
    """The slides at ``slides`` (positions counted from 0)."""

    slides: list[int] = field(default_factory=list)


def _picked(pres: Any, indexes: list[int]) -> list[int]:
    if not indexes:
        raise invalid("name at least one slide")
    return sorted({slide_index(pres, i) for i in indexes})


def delete_slides(session: DocumentSession, params: SlidesParams) -> dict[str, Any]:
    s = lectern(session)
    pres = s.presentation
    picked = _picked(pres, params.slides)
    with s.edit(kind="delete_slide") as deck:
        for i in reversed(picked):
            del deck.slides[i]
    s.selection.slide_index = max(0, min(picked[0], len(pres.slides) - 1))
    s.selection.shape_ids = []
    return {"deleted": len(picked), "slides": len(pres.slides)}


def duplicate_slides(session: DocumentSession, params: SlidesParams) -> dict[str, Any]:
    s = lectern(session)
    pres = s.presentation
    picked = _picked(pres, params.slides)
    made: list[int] = []
    with s.edit(kind="duplicate_slide") as deck:
        copies = [dup_slide(deck.slides[i]) for i in picked]
        at = picked[-1] + 1
        for k, copy in enumerate(copies):
            deck.slides.insert(at + k, copy)
            made.append(at + k)
    s.selection.slide_index = made[0]
    return {"slides": made, "count": len(pres.slides)}


@dataclass
class MoveSlideParams:
    """Move slide ``slide`` so it ends up at position ``to``."""

    slide: int
    to: int


def move_slide(session: DocumentSession, params: MoveSlideParams) -> dict[str, Any]:
    s = lectern(session)
    pres = s.presentation
    src = slide_index(pres, params.slide)
    dst = slide_index(pres, params.to)
    if src != dst:
        with s.edit(kind="move_slide") as deck:
            deck.slides.insert(dst, deck.slides.pop(src))
    s.selection.slide_index = dst
    return {"slide": dst}


@dataclass
class SetLayoutParams:
    """Lay ``slides`` out with ``layout``, keeping their text and content."""

    layout: str
    slides: list[int] = field(default_factory=list)


def set_layout(session: DocumentSession, params: SetLayoutParams) -> dict[str, Any]:
    s = lectern(session)
    pres = s.presentation
    picked = _picked(pres, params.slides or [s.selection.slide_index])
    layout = _layout_key(
        params.layout, *(pres.get_design_for_slide(pres.slides[i]) for i in picked)
    )
    with s.edit(kind="canvas") as deck:
        for i in picked:
            deck.apply_layout(deck.slides[i], layout)
    return {"slides": picked, "layout": layout}


@dataclass
class SetBackgroundParams:
    """Fill the background of ``slides`` (all slides when ``all`` is set) with ``fill``.

    ``fill`` holds :class:`Fill` fields such as ``{"type": "solid", "color": "#1F3864"}``;
    None goes back to the design's background.
    """

    fill: dict[str, Any] | None = None
    slides: list[int] = field(default_factory=list)
    all: bool = False


def set_background(session: DocumentSession, params: SetBackgroundParams) -> dict[str, Any]:
    s = lectern(session)
    pres = s.presentation
    picked = (
        list(range(len(pres.slides)))
        if params.all
        else _picked(pres, params.slides or [s.selection.slide_index])
    )
    make_fill(params.fill)  # validate before changing anything
    with s.edit(kind="canvas") as deck:
        for i in picked:
            deck.slides[i].bg = make_fill(params.fill)
    return {"slides": picked}


@dataclass
class HideGraphicsParams:
    """Hide the master's background graphics on ``slides``, or show them again."""

    slides: list[int] = field(default_factory=list)
    hidden: bool = True


def hide_graphics(session: DocumentSession, params: HideGraphicsParams) -> dict[str, Any]:
    s = lectern(session)
    picked = _picked(s.presentation, params.slides or [s.selection.slide_index])
    with s.edit(kind="canvas") as deck:
        for i in picked:
            deck.slides[i].hide_master = params.hidden
    return {"slides": picked, "hidden": params.hidden}


@dataclass
class SetHideParams:
    """Hide ``slides`` in the slide show, or show them again."""

    slides: list[int] = field(default_factory=list)
    hidden: bool = True


def set_hide(session: DocumentSession, params: SetHideParams) -> dict[str, Any]:
    s = lectern(session)
    pres = s.presentation
    picked = _picked(pres, params.slides or [s.selection.slide_index])
    with s.edit(kind="hide_slide") as deck:
        for i in picked:
            deck.slides[i].hidden = bool(params.hidden)
    return {"slides": picked, "hidden": bool(params.hidden)}


@dataclass
class ApplyDesignParams:
    """Apply the built-in design ``design`` to ``slides`` (every slide when empty)."""

    design: str
    slides: list[int] = field(default_factory=list)


def apply_design(session: DocumentSession, params: ApplyDesignParams) -> dict[str, Any]:
    s = lectern(session)
    keys = [d.key for d in DESIGNS]
    if params.design not in keys:
        raise invalid(f"unknown design {params.design!r}", design=params.design, designs=keys)
    pres = s.presentation
    picked = _picked(pres, params.slides) if params.slides else list(range(len(pres.slides)))
    with s.edit(kind="canvas") as deck:
        design_id = deck.apply_design(params.design, [deck.slides[i] for i in picked])
    return {"design_id": design_id, "slides": picked}


def commands() -> list[CommandSpec]:
    spec = spec_factory(SCOPE_SLIDES)
    return [
        spec(
            "lectern.slide.add",
            "新幻灯片",
            add_slide,
            AddSlideParams,
            "Insert a new slide with a layout, after the current slide or at a position.",
        ),
        spec(
            "lectern.slide.delete",
            "删除幻灯片",
            delete_slides,
            SlidesParams,
            "Delete one or more slides.",
        ),
        spec(
            "lectern.slide.duplicate",
            "复制幻灯片",
            duplicate_slides,
            SlidesParams,
            "Duplicate slides; the copies follow the last of them.",
        ),
        spec(
            "lectern.slide.move",
            "移动幻灯片",
            move_slide,
            MoveSlideParams,
            "Move a slide to another position.",
            change_scope=SCOPE_SLIDE_ORDER,
        ),
        spec(
            "lectern.slide.set_layout",
            "版式",
            set_layout,
            SetLayoutParams,
            "Re-apply a slide layout, keeping the slides' text and content.",
        ),
        spec(
            "lectern.slide.hide_graphics",
            "隐藏背景图形",
            hide_graphics,
            HideGraphicsParams,
            "Hide the master's background graphics on slides, or show them again.",
        ),
        spec(
            "lectern.slide.set_background",
            "背景",
            set_background,
            SetBackgroundParams,
            "Set or clear the background fill of slides.",
        ),
        spec(
            "lectern.slide.set_hide",
            "隐藏幻灯片",
            set_hide,
            SetHideParams,
            "Hide slides in the slide show, or show them again.",
        ),
        spec(
            "lectern.slide.apply_design",
            "应用设计模板",
            apply_design,
            ApplyDesignParams,
            "Apply a built-in design to some or all slides.",
            change_scope=SCOPE_THEME,
        ),
    ]
