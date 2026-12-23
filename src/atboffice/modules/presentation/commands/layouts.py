# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``lectern.layout.*``: custom slide layouts and their placeholders (#812)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from atboffice.control.commands import CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.core.i18n import safe_tr
from atboffice.modules.presentation.commands._common import invalid, lectern, spec_factory
from atboffice.modules.presentation.commands.session import PRESENTATION, SCOPE_THEME
from atboffice.modules.presentation.models.custom_layouts import (
    PLACEHOLDER_TYPES,
    CustomLayout,
    new_layout_key,
)
from atboffice.modules.presentation.models.designs import DEFAULT_PH_FRACTIONS, DesignTemplate
from atboffice.modules.presentation.models.layouts import LAYOUTS, layout_frames


def _design(pres: Any, design_id: str | None, slide: Any) -> DesignTemplate:
    if design_id is None:
        return pres.get_design_for_slide(slide)  # type: ignore[no-any-return]
    if design_id not in pres.designs:
        raise invalid(f"unknown design {design_id!r}", designs=list(pres.designs))
    return pres.designs[design_id]  # type: ignore[no-any-return]


def _find(pres: Any, key: str) -> tuple[DesignTemplate, CustomLayout]:
    for design in pres.designs.values():
        layout = design.custom_layout(key)
        if layout is not None:
            return design, layout
    known = [c.key for d in pres.designs.values() for c in d.layouts]
    raise invalid(f"unknown custom layout {key!r}", layout=key, layouts=known)


def _summary(design: DesignTemplate, layout: CustomLayout) -> dict[str, Any]:
    return {
        "layout": layout.key,
        "name": layout.name,
        "design_id": design.id,
        "placeholders": [dict(f) for f in layout.frames],
    }


def list_layouts(session: DocumentSession, params: Any = None) -> dict[str, Any]:
    pres = lectern(session).presentation
    return {
        "built_in": [{"layout": i.key, "name": i.name} for i in LAYOUTS],
        "custom": [_summary(d, c) for d in pres.designs.values() for c in d.layouts],
    }


@dataclass
class AddLayoutParams:
    """A new layout with a title, named ``name``, on design ``design_id``.

    The current slide's design is used when ``design_id`` is omitted.
    """

    name: str = ""
    design_id: str | None = None


def add_layout(session: DocumentSession, params: AddLayoutParams) -> dict[str, Any]:
    s = lectern(session)
    design_id = _design(s.presentation, params.design_id, s.current_slide).id
    with s.edit(kind="layout") as deck:
        design = deck.designs[design_id]
        name = params.name.strip()
        if not name:
            taken = {c.name for c in design.layouts}
            n = 1
            while (name := safe_tr("自定义版式 {0}").format(n)) in taken:
                n += 1
        frames = [
            {k: round(v, 2) if isinstance(v, float) else v for k, v in f.items()}
            for f in layout_frames("titleOnly", design)
        ]
        layout = CustomLayout(key=new_layout_key(), name=name, frames=frames)
        design.layouts.append(layout)
    return _summary(design, layout)


@dataclass
class AddPlaceholderParams:
    """Add a placeholder to custom layout ``layout``.

    ``type`` is ``obj`` (any content), ``body`` (text), ``pic``, ``chart`` or ``tbl``.
    The box is in points; without ``w`` and ``h`` a default box is used. Slides already
    on the layout get the placeholder when the layout is applied to them again.
    """

    layout: str
    type: str = "obj"
    vertical: bool = False
    x: float | None = None
    y: float | None = None
    w: float | None = None
    h: float | None = None


def add_placeholder(session: DocumentSession, params: AddPlaceholderParams) -> dict[str, Any]:
    s = lectern(session)
    pres = s.presentation
    _find(pres, params.layout)
    if params.type not in PLACEHOLDER_TYPES:
        raise invalid(f"unknown placeholder {params.type!r}", types=list(PLACEHOLDER_TYPES))
    if params.vertical and params.type not in ("obj", "body"):
        raise invalid("only content and text placeholders can be vertical", type=params.type)
    for side in (params.w, params.h):
        if side is not None and side <= 0:
            raise invalid("a placeholder needs a width and height above 0")
    with s.edit(kind="layout") as deck:
        design, layout = _find(deck, params.layout)
        bx, by, bw, bh = design.placeholder_frames.get(
            "body", (deck.w * 0.05, deck.h * 0.23, deck.w * 0.9, deck.h * 0.66)
        )
        # Each default box starts a little further in, so none hides the one before.
        step = 12.0 * (sum(f["type"] not in ("title", "ctrTitle") for f in layout.frames) % 8)
        box = {
            "x": bx + step if params.x is None else params.x,
            "y": by + step if params.y is None else params.y,
            "w": bw * 0.5 if params.w is None else params.w,
            "h": bh * 0.5 if params.h is None else params.h,
        }
        frame: dict[str, Any] = {"type": params.type, "idx": layout.next_idx()}
        frame.update((k, round(float(v), 2)) for k, v in box.items())
        if params.vertical:
            frame["vert"] = "eaVert"
        layout.frames.append(frame)
    return {"layout": layout.key, "placeholder": dict(frame)}


@dataclass
class RenameLayoutParams:
    """Name custom layout ``layout`` ``name``."""

    layout: str
    name: str


def rename_layout(session: DocumentSession, params: RenameLayoutParams) -> dict[str, Any]:
    s = lectern(session)
    _find(s.presentation, params.layout)
    name = params.name.strip()
    if not name:
        raise invalid("a layout needs a name")
    with s.edit(kind="layout") as deck:
        design, layout = _find(deck, params.layout)
        layout.name = name
    return _summary(design, layout)


@dataclass
class DeleteLayoutParams:
    """Delete custom layout ``layout``; no slide may use it."""

    layout: str


def delete_layout(session: DocumentSession, params: DeleteLayoutParams) -> dict[str, Any]:
    s = lectern(session)
    pres = s.presentation
    design, _layout = _find(pres, params.layout)
    if pres.layout_in_use(design.id, params.layout):
        raise invalid(safe_tr("无法删除版式：仍有幻灯片使用它"), layout=params.layout)
    with s.edit(kind="layout") as deck:
        design, layout = _find(deck, params.layout)
        design.layouts.remove(layout)
    return {"deleted": params.layout}


@dataclass
class LayoutTitleParams:
    """Show or remove the title placeholder of custom layout ``layout``."""

    layout: str
    show: bool = True


def set_layout_title(session: DocumentSession, params: LayoutTitleParams) -> dict[str, Any]:
    s = lectern(session)
    _find(s.presentation, params.layout)
    with s.edit(kind="layout") as deck:
        design, layout = _find(deck, params.layout)
        frames = [f for f in layout.frames if f["type"] not in ("title", "ctrTitle")]
        if params.show:
            old = [f for f in layout.frames if f not in frames]
            title = layout_frames("titleOnly", design)[0]
            frames = [*(old or [title]), *frames]
        deck.update_layout(design, layout, frames)
    return _summary(design, layout)


@dataclass
class LayoutGraphicsParams:
    """Hide the master's graphics on custom layout ``layout``, or show them again."""

    layout: str
    hidden: bool = True


def hide_layout_graphics(session: DocumentSession, params: LayoutGraphicsParams) -> dict[str, Any]:
    s = lectern(session)
    _find(s.presentation, params.layout)
    with s.edit(kind="layout") as deck:
        design, layout = _find(deck, params.layout)
        layout.hides_master = params.hidden
        for slide in deck.slides:
            if slide.layout == layout.key and deck.get_design_for_slide(slide) is design:
                slide.layout_hides_master = params.hidden
    return {"layout": layout.key, "hidden": params.hidden}


@dataclass
class MasterFootersParams:
    """Which footer placeholders the slide master of ``design_id`` has.

    ``None`` leaves one as it is; without ``design_id`` it is the first slide's design.
    """

    design_id: str | None = None
    date: bool | None = None
    footer: bool | None = None
    number: bool | None = None


def set_master_footers(session: DocumentSession, params: MasterFootersParams) -> dict[str, Any]:
    s = lectern(session)
    pres = s.presentation
    first = pres.slides[0] if pres.slides else None
    design_id = _design(pres, params.design_id, first).id
    wanted = {"dt": params.date, "ftr": params.footer, "sldNum": params.number}
    with s.edit(kind="layout") as deck:
        design = deck.designs[design_id]
        for kind, show in wanted.items():
            if show:
                fx, fy, fw, fh = DEFAULT_PH_FRACTIONS[kind]
                box = (fx * deck.w, fy * deck.h, fw * deck.w, fh * deck.h)
                design.placeholder_frames.setdefault(kind, box)
            elif show is not None:
                design.placeholder_frames.pop(kind, None)
    return {
        "design_id": design_id,
        "placeholders": [k for k in wanted if k in design.placeholder_frames],
    }


def commands() -> list[CommandSpec]:
    spec = spec_factory(SCOPE_THEME)
    return [
        CommandSpec(
            name="lectern.layout.list",
            label="读取版式列表",
            run=list_layouts,
            kind=PRESENTATION,
            summary="List the built-in layouts and the deck's custom ones with their placeholders.",
            read_only=True,
        ),
        spec(
            "lectern.layout.add",
            "插入版式",
            add_layout,
            AddLayoutParams,
            "Add a custom slide layout with a title to a design.",
        ),
        spec(
            "lectern.layout.add_placeholder",
            "插入占位符",
            add_placeholder,
            AddPlaceholderParams,
            "Add a content, text, picture, chart or table placeholder to a custom layout.",
        ),
        spec(
            "lectern.layout.rename",
            "重命名版式",
            rename_layout,
            RenameLayoutParams,
            "Rename a custom layout.",
        ),
        spec(
            "lectern.layout.delete",
            "删除版式",
            delete_layout,
            DeleteLayoutParams,
            "Delete a custom layout no slide uses.",
        ),
        spec(
            "lectern.layout.set_title",
            "标题占位符",
            set_layout_title,
            LayoutTitleParams,
            "Show or remove the title placeholder of a custom layout.",
        ),
        spec(
            "lectern.layout.hide_graphics",
            "隐藏背景图形",
            hide_layout_graphics,
            LayoutGraphicsParams,
            "Hide the master's background graphics on a custom layout.",
        ),
        spec(
            "lectern.master.set_footers",
            "母版版式",
            set_master_footers,
            MasterFootersParams,
            "Choose the date, footer and slide number placeholders of the slide master.",
        ),
    ]
