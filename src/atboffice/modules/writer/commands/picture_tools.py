# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Corrections, Artistic Effects, Remove Background and Picture Layout (#897).

Brightness and contrast are properties of the picture. An artistic effect and a removed
background change its pixels; the picture as it was stays in the session, so choosing
another effect or none starts from it again. The file holds the result.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Any, Literal

from atboffice.control.commands import CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.core.i18n import safe_tr
from atboffice.drawing.dml import DmlFill
from atboffice.drawing.shape_style import DmlLine
from atboffice.modules.presentation.tools.picture_effects import artistic, remove_background
from atboffice.modules.writer.commands._common import fresh, quire
from atboffice.modules.writer.commands.object_format import (
    _show_bytes,
    _written_from_model,
    is_picture,
    picture_bytes,
)
from atboffice.modules.writer.commands.objects import _invalid, _pick, anchored_objects
from atboffice.modules.writer.commands.session import WRITER, QuireSession
from atboffice.modules.writer.io.drawing_patch import LUMINANCE, mark_raw_edit
from atboffice.modules.writer.models.document import Paragraph, Story, TextItem, reindex
from atboffice.modules.writer.models.drawing import PictureItem, ShapeChild, ShapeItem, WrapDist
from atboffice.modules.writer.models.groups import as_member
from atboffice.modules.writer.models.picture_style import (
    PICTURE_EFFECTS_KEY,
    PICTURE_SOURCE_KEY,
    picture_effects,
)
from atboffice.modules.writer.models.properties import RunProperties

Effect = Literal["none", "blur", "soften", "mosaic", "pencil", "photocopy"]
CaptionLayout = Literal["below", "overlay", "right"]


def _pictures(q: QuireSession, indexes: list[int]) -> list[PictureItem]:
    items = [item for _p, item in _pick(fresh(q.document), indexes)]
    pictures = [i for i in items if is_picture(i) and isinstance(i, PictureItem)]
    if not pictures:
        raise _invalid(safe_tr("请先选择一张图片"))
    return pictures


# -- corrections -----------------------------------------------------------------------


@dataclass
class CorrectPicturesParams:
    """Set ``brightness`` and ``contrast``, from -1 to 1; 0 is the picture as it is."""

    objects: list[int]
    brightness: float | None = None
    contrast: float | None = None


def correct_pictures(session: DocumentSession, params: CorrectPicturesParams) -> dict[str, Any]:
    q = quire(session)
    pictures = _pictures(q, params.objects)
    values = {
        name: round(float(value), 4)
        for name, value in (("brightness", params.brightness), ("contrast", params.contrast))
        if value is not None
    }
    if not values:
        raise _invalid("give a brightness, a contrast or both")
    if any(not -1.0 <= v <= 1.0 for v in values.values()):
        raise _invalid("brightness and contrast must be -1..1")

    def mutate() -> bool:
        changed = False
        for item in pictures:
            if all(getattr(item, name) == value for name, value in values.items()):
                continue
            for name, value in values.items():
                setattr(item, name, value)
            mark_raw_edit(item, LUMINANCE)
            _written_from_model(item)
            changed = True
        return changed

    q.edit(mutate, "更正")
    return {"pictures": len(pictures), **values}


# -- effects ---------------------------------------------------------------------------


@dataclass
class PictureEffectsParams:
    """Give pictures an artistic ``effect`` or make their background transparent.

    What is left out stays. ``none`` and ``remove_background`` false bring the picture
    back as it was; that works until the document is closed.
    """

    objects: list[int]
    effect: Effect | None = None
    remove_background: bool | None = None


def apply_picture_effects(session: DocumentSession, params: PictureEffectsParams) -> dict[str, Any]:
    q = quire(session)
    pictures = _pictures(q, params.objects)
    if params.effect is None and params.remove_background is None:
        raise _invalid("say what to change: effect or remove_background")

    made: list[tuple[PictureItem, dict[str, Any], dict[str, Any], bytes, str]] = []
    for item in pictures:
        old = picture_effects(item)
        new = dict(old)
        if params.effect is not None:
            new["effect"] = "" if params.effect == "none" else params.effect
        if params.remove_background is not None:
            new["background"] = params.remove_background
        if new == old:
            continue
        source = item.raw_data.get(PICTURE_SOURCE_KEY)
        if source is None:
            data = picture_bytes(q, item)
            if data is None:
                raise _invalid(safe_tr("无法读取此图片"))
            ext = item.raw_data.get("ext") or item.image_part.rpartition(".")[2] or "png"
            source = {"bytes": data, "ext": str(ext).lower()}
        data, ext = source["bytes"], source["ext"]
        if new["background"] or new["effect"]:
            data, ext = _with_effects(data, new), "png"
        made.append((item, source, new, data, ext))

    def mutate() -> bool:
        for item, source, effects, data, ext in made:
            _show_bytes(item, data, ext)
            if effects["background"] or effects["effect"]:
                item.raw_data[PICTURE_SOURCE_KEY] = source
                item.raw_data[PICTURE_EFFECTS_KEY] = effects
        return bool(made)

    q.edit(mutate, "图片效果")
    return {"pictures": len(made)}


def _with_effects(data: bytes, effects: dict[str, Any]) -> bytes:
    if effects["background"]:
        try:
            data = remove_background(data)
        except ValueError as exc:
            if "background" not in str(exc):
                raise _invalid(safe_tr("无法读取此图片")) from exc
            raise _invalid(safe_tr("在此图片中找不到可以删除的背景")) from exc
    if effects["effect"]:
        try:
            data = artistic(data, effects["effect"])
        except ValueError as exc:
            raise _invalid(safe_tr("无法读取此图片")) from exc
    return data


# -- layout ----------------------------------------------------------------------------


@dataclass
class CaptionPictureParams:
    """Group picture ``object`` with a caption: ``below`` it, over it, or to its ``right``.

    ``text`` left out means the picture's description or name.
    """

    object: int
    layout: CaptionLayout = "below"
    text: str | None = None


def _caption_box(item: PictureItem, layout: str) -> tuple[float, float, float, float]:
    """The caption's x, y, width and height, from the picture's top left corner."""
    band = max(20.0, min(36.0, round(item.height * 0.2, 2)))
    if layout == "right":
        return item.width, 0.0, max(72.0, round(item.width * 0.6, 2)), item.height
    top = item.height if layout == "below" else max(0.0, item.height - band)
    return 0.0, top, item.width, band


def caption_picture(session: DocumentSession, params: CaptionPictureParams) -> dict[str, Any]:
    q = quire(session)
    doc = fresh(q.document)
    (item,) = _pictures(q, [params.object])
    para = next(p for p, found in anchored_objects(doc) if found is item)
    text = item.alt_text or item.name if params.text is None else params.text
    x, y, w, h = _caption_box(item, params.layout)
    over = params.layout == "overlay"

    def mutate() -> int:
        line = Paragraph(
            runs=[TextItem(text.strip(), RunProperties(color="#FFFFFF" if over else "auto"))]
        )
        line.p_pr.jc, line.p_pr.jc_explicit = "center", True
        caption = ShapeItem(
            name=safe_tr("标题"),
            width=w,
            height=h,
            fill=DmlFill(kind="solid", color="#000000", alpha=0.55)
            if over
            else DmlFill(kind="none"),
            line=DmlLine(visible=False),
            story=Story(kind="textbox", blocks=[line]),
            v_anchor="ctr",
        )
        place = copy.deepcopy(item.float_pr)
        if place is not None:  # sizes and outlines were those of the picture alone
            place.size_rel_h = place.size_rel_v = None
            place.wrap_polygon = None
            place.wrap_polygon_edited = False
            place.effect_extent = WrapDist(0.0, 0.0, 0.0, 0.0)
        group = ShapeItem(
            name=f"Group {sum(1 for _ in anchored_objects(doc)) + 1}",
            width=round(max(item.width, x + w), 2),
            height=round(max(item.height, y + h), 2),
            r_pr=item.r_pr,
            float_pr=place,
            rotation=item.rotation,
            alt_text=item.alt_text,
        )
        group.hidden = item.hidden
        item.rotation = 0.0
        group.children = [
            ShapeChild(as_member(item), 0.0, 0.0),
            ShapeChild(caption, x, y),
        ]
        at = next(i for i, run in enumerate(para.runs) if run is item)
        para.runs[at] = group
        reindex(doc)
        return next(i for i, (_p, found) in enumerate(anchored_objects(doc)) if found is group)

    return {"object": q.edit(mutate, "图片版式"), "layout": params.layout}


def commands() -> list[CommandSpec]:
    rows: tuple[tuple[str, str, Any, type, str], ...] = (
        (
            "correct",
            "更正",
            correct_pictures,
            CorrectPicturesParams,
            "Set the brightness and contrast of pictures.",
        ),
        (
            "apply_effects",
            "图片效果",
            apply_picture_effects,
            PictureEffectsParams,
            "Give pictures an artistic effect or remove their background.",
        ),
        (
            "caption",
            "图片版式",
            caption_picture,
            CaptionPictureParams,
            "Group a picture with a caption below it, over it or beside it.",
        ),
    )
    return [
        CommandSpec(
            name=f"quire.picture.{name}",
            label=label,
            run=run,
            params_model=model,
            kind=WRITER,
            summary=summary,
            scope="blocks",
        )
        for name, label, run, model, summary in rows
    ]
