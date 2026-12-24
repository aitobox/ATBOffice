# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Commands of Picture Tools, Drawing Tools and the Review tab (#812)."""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from PySide6.QtCore import QRectF

from atboffice.control.commands import CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.drawing.dml_painter import DASH_PATTERNS
from atboffice.drawing.object_styles import arrow_ends
from atboffice.drawing.preset_geometries import OPEN_GEOMETRIES
from atboffice.modules.presentation.commands._common import (
    invalid,
    lectern,
    make_line,
    new_shape_id,
    shape_of,
    slide_of,
    spec_factory,
)
from atboffice.modules.presentation.commands.session import SCOPE_SHAPES, SCOPE_SLIDES
from atboffice.modules.presentation.models.shape import Fill, Line, Shadow, Shape, iter_shapes
from atboffice.modules.presentation.models.text import Paragraph, TextBody, TextRun
from atboffice.modules.presentation.tools import arrange
from atboffice.modules.presentation.tools.picture_effects import (
    ARTISTIC_EFFECTS,
    apply_effects,
    artistic,
    compress,
    effects_of,
    fit_rect,
    remove_background,
    replace_media,
)
from atboffice.modules.presentation.tools.pictures import image_size
from atboffice.modules.presentation.tools.text_targets import shape_bodies
from atboffice.utils.chinese_convert import to_simplified, to_traditional


def _picture_bytes(pres: Any, shape: Shape) -> bytes:
    item = shape.media_item
    data = item.poster_bytes if item is not None and item.poster_bytes else None
    data = data or pres.props.get("_media_map", {}).get(shape.media or "")
    if not data or (item is not None and (item.is_audio or item.is_video)):
        raise invalid(f"shape {shape.id!r} is not a picture", shape_id=shape.id)
    return data  # type: ignore[no-any-return]


@dataclass
class FormatShapesParams:
    """Set effects, visibility or the name of shapes; a field left out keeps its value.

    ``shadow`` holds :class:`Shadow` fields in points and degrees (``blur``, ``dist``,
    ``alpha``, ``color``, ``angle``); ``glow`` holds ``rad``, ``color`` and ``alpha``.
    An empty object removes the effect. ``line`` replaces the whole outline, while
    ``line_color`` ("none" for no outline), ``line_width`` (points), ``line_dash`` and
    ``arrows`` change that part of it only. ``arrows`` are the arrowheads of the lines and
    connectors among the shapes.
    """

    slide: int
    shape_ids: list[str]
    shadow: dict[str, Any] | None = None
    glow: dict[str, Any] | None = None
    line: dict[str, Any] | None = None
    line_color: str | None = None
    line_width: float | None = None
    line_dash: str | None = None
    arrows: Literal["none", "end", "start", "both", "stealth", "oval"] | None = None
    geom: str | None = None
    hidden: bool | None = None
    name: str | None = None


_SHADOW_FIELDS = {"blur", "dist", "alpha", "color", "angle", "sx", "sy", "algn"}
_GLOW_FIELDS = {"rad", "color", "alpha"}


def is_line(shape: Shape) -> bool:
    """Whether ``shape`` is a line or connector, which can have arrowheads."""
    return shape.is_connector or shape.geom in OPEN_GEOMETRIES


def _change_line(shape: Shape, params: FormatShapesParams) -> None:
    """Set the colour, width, dash or arrows of the outline; a hidden outline is shown."""
    if params.line_color == "none":
        shape.line = Line.none()
        return
    old = shape.line
    line = copy.deepcopy(old) if old.type != "none" else Line(color="#000000", width=1.0)
    if params.line_color is not None:
        line.color = params.line_color
    if params.line_width is not None:
        line.width = params.line_width
    if params.line_dash is not None:
        line.dash, line.custom_dash = params.line_dash, None
    if params.arrows is not None and is_line(shape):
        line.head, line.tail = arrow_ends(params.arrows)
    shape.line = line


def format_shapes(session: DocumentSession, params: FormatShapesParams) -> dict[str, Any]:
    s = lectern(session)
    slide = slide_of(s.presentation, params.slide)
    shapes = [shape_of(slide, sid) for sid in params.shape_ids]
    for values, allowed in ((params.shadow, _SHADOW_FIELDS), (params.glow, _GLOW_FIELDS)):
        if unknown := sorted(set(values or {}) - allowed):
            raise invalid(f"unknown effect field(s) {', '.join(unknown)}", allowed=sorted(allowed))
    if params.name is not None and (len(shapes) != 1 or not params.name.strip()):
        raise invalid("give one shape and a name that is not empty")
    if params.line_width is not None and params.line_width <= 0:
        raise invalid("line_width must be more than 0 points")
    if params.line_dash is not None and params.line_dash not in DASH_PATTERNS:
        raise invalid(f"unknown dash {params.line_dash!r}", dashes=list(DASH_PATTERNS))
    if params.arrows is not None and not any(is_line(sh) for sh in shapes):
        raise invalid("only lines and connectors have arrowheads")
    line = make_line(params.line)
    part_of_line = (params.line_color, params.line_width, params.line_dash)
    with s.edit(kind="canvas"):
        for shape in shapes:
            if params.shadow is not None:
                shape.shadow = Shadow(**params.shadow) if params.shadow else None
                shape.effect_ref = 0  # its own effects replace the theme's
            if params.glow is not None:
                shape.glow = dict(params.glow) or None
            if line is not None:
                shape.line = copy.deepcopy(line)
            if any(v is not None for v in part_of_line) or (
                params.arrows is not None and is_line(shape)
            ):
                _change_line(shape, params)
            if params.geom is not None:
                shape.geom, shape.adj, shape.custom_path = params.geom, None, None
            if params.hidden is not None:
                shape.hidden = params.hidden
            if params.name is not None:
                shape.name = params.name.strip()
    return {"shapes": [sh.id for sh in shapes]}


@dataclass
class TextEffectsParams:
    """Colour, outline and shadow of all the text in shapes.

    ``fill`` is a colour. ``outline`` is ``{"w": points, "color": colour}`` and
    ``shadow`` true or false; an empty outline removes it.
    """

    slide: int
    shape_ids: list[str]
    fill: str | None = None
    outline: dict[str, Any] | None = None
    shadow: bool | None = None


def _bodies(shape: Shape) -> list[TextBody]:
    """Every text body of the shape: its own, its table cells' and its group members'."""
    return [body for _key, _owner, body in shape_bodies(shape)]


def set_text_effects(session: DocumentSession, params: TextEffectsParams) -> dict[str, Any]:
    s = lectern(session)
    slide = slide_of(s.presentation, params.slide)
    shapes = [shape_of(slide, sid) for sid in params.shape_ids]
    runs = [r for sh in shapes for b in _bodies(sh) for p in b.paragraphs for r in p.runs]
    if not runs:
        raise invalid("the shapes hold no text", shape_ids=params.shape_ids)
    if params.outline and not params.outline.get("color"):
        raise invalid("an outline needs a color")
    with s.edit(kind="canvas"):
        for run in runs:
            if params.fill is not None:
                run.color, run.grad = params.fill, None
            if params.outline is not None:
                run.outline = dict(params.outline) or None
            if params.shadow is not None:
                run.shadow = params.shadow
                run.shadow_fx = run.shadow_fx if params.shadow else None
    return {"runs": len(runs)}


@dataclass
class QuickStyleParams:
    """Give shapes a ready-made ``fill`` colour, ``line`` colour and ``text`` colour."""

    slide: int
    shape_ids: list[str]
    fill: str
    line: str
    text: str


def apply_quick_style(session: DocumentSession, params: QuickStyleParams) -> dict[str, Any]:
    s = lectern(session)
    slide = slide_of(s.presentation, params.slide)
    shapes = [shape_of(slide, sid) for sid in params.shape_ids]
    with s.edit(kind="canvas"):
        for shape in shapes:
            shape.fill = Fill.solid(params.fill)
            shape.line = Line(color=params.line, width=max(1.0, shape.line.width))
            shape.effect_ref = shape.effect_ref or 2  # so Design > Effects reaches it
            for body in _bodies(shape):
                for run in (r for p in body.paragraphs for r in p.runs):
                    run.color, run.grad = params.text, None
    return {"shapes": [sh.id for sh in shapes]}


@dataclass
class PictureEffectParams:
    """Change the pixels of pictures.

    ``effect`` is ``remove_background`` or an artistic effect: blur, soften, mosaic,
    pencil, photocopy or none. A picture has one artistic effect at a time.
    """

    slide: int
    shape_ids: list[str]
    effect: str


def apply_picture_effect(session: DocumentSession, params: PictureEffectParams) -> dict[str, Any]:
    s = lectern(session)
    names = ["remove_background", "none", *ARTISTIC_EFFECTS]
    if params.effect not in names:
        raise invalid(f"unknown picture effect {params.effect!r}", effects=names)
    slide = slide_of(s.presentation, params.slide)
    media = s.presentation.props.get("_media_map", {})
    results = []
    for shape in [shape_of(slide, sid) for sid in params.shape_ids]:
        shown = _picture_bytes(s.presentation, shape)
        how = effects_of(s.presentation, shape)
        if params.effect == "remove_background":
            how["background"] = True
        else:
            how["effect"] = "" if params.effect == "none" else params.effect
        source = media.get(how["source"] or "") or shown
        try:
            data = remove_background(source) if how["background"] else source
            if how["effect"]:
                data = artistic(data, how["effect"])
        except ValueError as exc:
            raise invalid(str(exc), shape_id=shape.id) from exc
        if data != shown:
            results.append((shape, source, data, how))
    if results:
        with s.edit(kind="canvas") as pres:
            for shape, source, data, how in results:
                apply_effects(pres, shape, source, data, how)
    return {"shapes": list(params.shape_ids)}


@dataclass
class CorrectPicturesParams:
    """Set the ``brightness`` and ``contrast`` of pictures, each from -1 to 1 (0: as it was)."""

    slide: int
    shape_ids: list[str]
    brightness: float = 0.0
    contrast: float = 0.0


def correct_pictures(session: DocumentSession, params: CorrectPicturesParams) -> dict[str, Any]:
    s = lectern(session)
    slide = slide_of(s.presentation, params.slide)
    if not (-1 <= params.brightness <= 1 and -1 <= params.contrast <= 1):
        raise invalid("brightness and contrast must be from -1 to 1")
    shapes = [shape_of(slide, sid) for sid in params.shape_ids]
    for shape in shapes:
        _picture_bytes(s.presentation, shape)
    with s.edit(kind="canvas"):
        for shape in shapes:
            shape.brightness, shape.contrast = params.brightness, params.contrast
    return {"shapes": [sh.id for sh in shapes]}


@dataclass
class ChangePictureParams:
    """Show the picture file ``path`` in shape ``shape_id``, fitted into the same place."""

    slide: int
    shape_id: str
    path: str


def change_picture(session: DocumentSession, params: ChangePictureParams) -> dict[str, Any]:
    s = lectern(session)
    slide = slide_of(s.presentation, params.slide)
    shape = shape_of(slide, params.shape_id)
    _picture_bytes(s.presentation, shape)
    path = Path(params.path)
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise invalid(f"cannot read {path.name}: {exc.strerror or exc}", path=str(path)) from exc
    size = image_size(data)
    if size is None:
        raise invalid(f"{path.name} is not a picture that can be shown", path=str(path))
    ext = path.suffix.lstrip(".").lower() or "png"
    with s.edit(kind="canvas") as pres:
        replace_media(pres, shape, data, "jpg" if ext == "jpeg" else ext)
        box = fit_rect(QRectF(shape.x, shape.y, shape.w, shape.h), *size)
        shape.x, shape.y = round(box.x(), 2), round(box.y(), 2)
        shape.w, shape.h = round(box.width(), 2), round(box.height(), 2)
        shape.crop = None
    return {"shape_id": shape.id, "w": shape.w, "h": shape.h}


@dataclass
class CompressPicturesParams:
    """Store pictures at ``ppi`` for the size shown; ``shape_ids`` empty means the whole deck.

    ``delete_cropped`` also drops the parts cropping hides.
    """

    slide: int = 0
    shape_ids: list[str] = field(default_factory=list)
    ppi: int = 150
    delete_cropped: bool = True


def compress_pictures(session: DocumentSession, params: CompressPicturesParams) -> dict[str, Any]:
    s = lectern(session)
    pres = s.presentation
    if not 36 <= params.ppi <= 600:
        raise invalid("ppi must be between 36 and 600", ppi=params.ppi)
    if params.shape_ids:
        slide = slide_of(pres, params.slide)
        shapes = [shape_of(slide, sid) for sid in params.shape_ids]
    else:
        shapes = [sh for sl in pres.slides for sh in iter_shapes(sl.shapes) if sh.type == "image"]
    smaller: list[tuple[Shape, bytes, str]] = []
    saved = 0
    for shape in shapes:
        item = shape.media_item
        if item is not None and (item.is_audio or item.is_video):
            continue
        data = _picture_bytes(pres, shape)
        try:
            crop = shape.crop if params.delete_cropped else None
            shown = (shape.w, shape.h) if crop or not shape.crop else (float("inf"),) * 2
            out = compress(data, *shown, params.ppi, crop) if shown[0] < 1e6 else None
        except ValueError:
            continue  # a metafile or unknown format stays as it is
        if out is not None:
            smaller.append((shape, *out))
            saved += len(data) - len(out[0])
    if smaller:
        with s.edit(kind="canvas") as deck:
            for shape, data, ext in smaller:
                replace_media(deck, shape, data, ext)
                shape.crop = None
    return {"compressed": len(smaller), "saved_bytes": saved}


#: Picture layouts: where the caption stands.
CAPTION_LAYOUTS = ("below", "overlay", "right")


@dataclass
class CaptionPictureParams:
    """Group each picture with a caption box: ``layout`` is below, overlay or right."""

    slide: int
    shape_ids: list[str]
    layout: str = "below"
    text: str = ""


def caption_pictures(session: DocumentSession, params: CaptionPictureParams) -> dict[str, Any]:
    s = lectern(session)
    if params.layout not in CAPTION_LAYOUTS:
        raise invalid(f"unknown layout {params.layout!r}", layouts=list(CAPTION_LAYOUTS))
    slide = slide_of(s.presentation, params.slide)
    shapes = [shape_of(slide, sid) for sid in params.shape_ids]
    for shape in shapes:
        _picture_bytes(s.presentation, shape)
        if shape not in slide.shapes:
            raise invalid("ungroup the picture first", shape_id=shape.id)
    groups = []
    with s.edit(kind="canvas"):
        for shape in shapes:
            band = max(24.0, min(48.0, shape.h * 0.2))
            x, y, w, h = shape.x, shape.y + shape.h, shape.w, band
            if params.layout == "overlay":
                y -= band
            elif params.layout == "right":
                x, y, w, h = shape.x + shape.w, shape.y, max(90.0, shape.w * 0.6), shape.h
            dark = params.layout == "overlay"
            run = TextRun(
                text=params.text or shape.alt or shape.name,
                size=14.0,
                color="#FFFFFF" if dark else "tx1",
            )
            caption = Shape(
                id=new_shape_id(slide, "cap"),
                type="text",
                name=f"Caption {shape.name}",
                x=round(x, 2),
                y=round(y, 2),
                w=round(w, 2),
                h=round(h, 2),
                fill=Fill.solid("#000000", 0.55) if dark else Fill.none(),
                line=Line.none(),
                text=TextBody(
                    anchor="ctr",
                    paragraphs=[Paragraph(props={"algn": "ctr"}, runs=[run])],
                ),
            )
            slide.shapes.insert(slide.shapes.index(shape) + 1, caption)
            group = arrange.group_shapes(slide, [shape, caption], new_shape_id(slide, "grp"))
            if group is not None:
                groups.append(group.id)
    return {"groups": groups}


@dataclass
class ConvertChineseParams:
    """Convert text ``to`` "traditional" or "simplified" characters.

    With ``shape_ids`` only those shapes on ``slide``; else the whole deck with its notes.
    """

    to: str
    slide: int | None = None
    shape_ids: list[str] = field(default_factory=list)


def convert_chinese(session: DocumentSession, params: ConvertChineseParams) -> dict[str, Any]:
    s = lectern(session)
    convert = {"traditional": to_traditional, "simplified": to_simplified}.get(params.to)
    if convert is None:
        raise invalid('to must be "traditional" or "simplified"', to=params.to)
    if params.shape_ids:
        if params.slide is None:
            raise invalid("name the slide the shapes are on")
        slide = slide_of(s.presentation, params.slide)
        shapes = [shape_of(slide, sid) for sid in params.shape_ids]
        notes = []
    else:
        notes = s.presentation.slides
        shapes = [sh for sl in notes for sh in sl.shapes]
    changed = 0
    with s.edit(kind="canvas"):
        for para in _paragraphs(shapes):
            # The whole paragraph decides, so a word split over two runs converts right.
            text = convert("".join(r.text for r in para.runs))
            at = 0
            for run in para.runs:
                new = text[at : at + len(run.text)]
                at += len(run.text)
                changed += new != run.text
                run.text = new
        for slide in notes:
            new = convert(slide.notes)
            changed += new != slide.notes
            slide.notes = new
    return {"changed": changed}


def _paragraphs(shapes: list[Shape]) -> list[Paragraph]:
    return [p for shape in shapes for body in _bodies(shape) for p in body.paragraphs]


@dataclass
class EditCommentParams:
    """Replace the text of comment ``comment_id`` on slide ``slide``."""

    slide: int
    comment_id: str
    text: str


def edit_comment(session: DocumentSession, params: EditCommentParams) -> dict[str, Any]:
    s = lectern(session)
    slide = slide_of(s.presentation, params.slide)
    comment = next((c for c in slide.comments if c.id == params.comment_id), None)
    if comment is None:
        raise invalid(f"slide {slide.id} has no comment {params.comment_id!r}")
    if not params.text.strip():
        raise invalid("a comment needs text; delete it instead")
    with s.edit(kind="canvas"):
        comment.text = params.text
    return {"comment_id": comment.id}


def commands() -> list[CommandSpec]:
    spec = spec_factory(SCOPE_SHAPES)
    slides = SCOPE_SLIDES
    return [
        spec(
            "lectern.shape.format",
            "设置形状格式",
            format_shapes,
            FormatShapesParams,
            "Set the shadow, glow, outline, geometry, visibility or name of shapes.",
        ),
        spec(
            "lectern.shape.quick_style",
            "快速样式",
            apply_quick_style,
            QuickStyleParams,
            "Give shapes matching fill, outline and text colours.",
        ),
        spec(
            "lectern.text.set_effects",
            "文本效果",
            set_text_effects,
            TextEffectsParams,
            "Set the fill colour, outline and shadow of the text in shapes.",
        ),
        spec(
            "lectern.picture.correct",
            "更正",
            correct_pictures,
            CorrectPicturesParams,
            "Set the brightness and contrast of pictures.",
        ),
        spec(
            "lectern.picture.apply_effect",
            "图片效果",
            apply_picture_effect,
            PictureEffectParams,
            "Remove a picture's background or give it an artistic effect.",
        ),
        spec(
            "lectern.picture.change",
            "更改图片",
            change_picture,
            ChangePictureParams,
            "Replace a picture with a file, keeping its place and effects.",
        ),
        spec(
            "lectern.picture.compress",
            "压缩图片",
            compress_pictures,
            CompressPicturesParams,
            "Reduce pictures to the resolution they are shown at.",
        ),
        spec(
            "lectern.picture.caption",
            "图片版式",
            caption_pictures,
            CaptionPictureParams,
            "Group pictures with a caption below, over or beside them.",
        ),
        spec(
            "lectern.text.convert_chinese",
            "简繁转换",
            convert_chinese,
            ConvertChineseParams,
            "Convert text between Simplified and Traditional Chinese characters.",
        ),
        spec(
            "lectern.comment.edit",
            "编辑批注",
            edit_comment,
            EditCommentParams,
            "Change the text of a comment.",
            change_scope=slides,
        ),
    ]
