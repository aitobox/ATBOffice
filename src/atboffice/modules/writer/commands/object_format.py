# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Size, fill, outline, effects and pictures of drawing objects (#872).

Objects are named by number, as in :mod:`atboffice.modules.writer.commands.objects`.
"""

from __future__ import annotations

import copy
import hashlib
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from atboffice.control.commands import CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.drawing.dml import DmlFill
from atboffice.drawing.object_styles import arrow_ends, effect_parts
from atboffice.drawing.preset_geometries import OPEN_GEOMETRIES
from atboffice.drawing.shape_style import DmlLine
from atboffice.modules.writer.commands._common import fresh, quire
from atboffice.modules.writer.commands.objects import (
    _invalid,
    _pick,
    anchored_objects,
    object_kind,
)
from atboffice.modules.writer.commands.session import WRITER, QuireSession
from atboffice.modules.writer.io.drawing_patch import (
    EFFECTS,
    FILL,
    LINE_COLOR,
    LINE_DASH,
    LINE_ENDS,
    LINE_WIDTH,
    PICTURE,
    TEXT_ANCHOR,
    mark_raw_edit,
)
from atboffice.modules.writer.layout.shape_text import invalidate_shape_text
from atboffice.modules.writer.models import text_effects
from atboffice.modules.writer.models.document import Paragraph, walk
from atboffice.modules.writer.models.drawing import Crop, DrawingObject, PictureItem, ShapeItem
from atboffice.modules.writer.models.picture_style import PICTURE_EFFECTS_KEY, PICTURE_SOURCE_KEY
from atboffice.modules.writer.models.properties import RunProperties

logger = logging.getLogger(__name__)

_HEX = re.compile(r"#[0-9A-Fa-f]{6}")
MIN_SIDE = 1.0
MAX_SIDE = 1584.0  # Word's limit, 22 inches


def _items(q: QuireSession, indexes: list[int]) -> list[DrawingObject]:
    return [item for _para, item in _pick(fresh(q.document), indexes)]


def is_picture(item: Any) -> bool:
    return isinstance(item, PictureItem) and object_kind(item) == "picture"


def _color(value: str, what: str) -> None:
    if value != "none" and _HEX.fullmatch(value) is None:
        raise _invalid(f'{what} must be "#RRGGBB" or "none", not {value!r}')


def _written_from_model(item: DrawingObject) -> None:
    """Save a VML object from the model: its stored XML has no place for the change."""
    if item.raw_xml and "spPr" not in item.raw_xml:
        item.raw_xml = None


# -- size ------------------------------------------------------------------------------


@dataclass
class ObjectSizeParams:
    """Make objects ``width`` by ``height`` points; a side left out follows the ratio.

    ``lock_aspect`` left out keeps the ratio of pictures only, as Word does.
    """

    objects: list[int]
    width: float | None = None
    height: float | None = None
    lock_aspect: bool | None = None


def set_object_size(session: DocumentSession, params: ObjectSizeParams) -> dict[str, Any]:
    q = quire(session)
    items = _items(q, params.objects)
    given = [v for v in (params.width, params.height) if v is not None]
    if not given:
        raise _invalid("give a width, a height or both")
    if any(not MIN_SIDE <= v <= MAX_SIDE for v in given):
        raise _invalid(f"a side must be {MIN_SIDE:g}..{MAX_SIDE:g} points")

    def size(item: DrawingObject) -> tuple[float, float]:
        w, h = params.width, params.height
        lock = not isinstance(item, ShapeItem) if params.lock_aspect is None else params.lock_aspect
        if w is None and h is not None:
            w = item.width * h / item.height if lock and item.height > 0 else item.width
        elif h is None and w is not None:
            h = item.height * w / item.width if lock and item.width > 0 else item.height
        assert w is not None and h is not None
        return round(min(w, MAX_SIDE), 2), round(min(h, MAX_SIDE), 2)

    def mutate() -> bool:
        changed = False
        for item in items:
            w, h = size(item)
            if (item.width, item.height) == (w, h):
                continue
            if isinstance(item, ShapeItem) and item.children and item.width and item.height:
                _scale_members(item, w / item.width, h / item.height)
            item.width, item.height = w, h
            if item.float_pr is not None:  # a share of the page would win over the size
                item.float_pr.size_rel_h = item.float_pr.size_rel_v = None
            changed = True
        return changed

    q.edit(mutate, "大小")
    return {"sizes": [[i.width, i.height] for i in items]}


def _scale_members(group: ShapeItem, sx: float, sy: float) -> None:
    for child in group.children:
        child.x, child.y = child.x * sx, child.y * sy
        if isinstance(child.item, ShapeItem) and child.item.children:
            _scale_members(child.item, sx, sy)
        child.item.width *= sx
        child.item.height *= sy


# -- fill, outline and effects ----------------------------------------------------------


@dataclass
class ObjectStyleParams:
    """Fill, outline, effects and text colour of objects; what is left out stays as it is.

    Colours are "#RRGGBB" or, but for ``text``, "none". ``line_width`` is in points. A
    picture has an outline (its border) and effects but no fill or text. ``arrows`` are the
    arrowheads of the lines and connectors among the objects. The effect "no_shadow" takes
    a shadow away and leaves a glow.

    ``text_line`` is the outline of the letters, ``text_line_width`` its width in points,
    ``text_effect`` a shadow or glow of the letters by the names of ``effect``, and
    ``text_reflection`` a reflection below them.
    """

    objects: list[int]
    fill: str | None = None
    line: str | None = None
    line_width: float | None = None
    line_dash: (
        Literal[
            "solid",
            "dot",
            "sysDot",
            "sysDash",
            "dash",
            "dashDot",
            "lgDash",
            "lgDashDot",
            "lgDashDotDot",
        ]
        | None
    ) = None
    arrows: Literal["none", "end", "start", "both", "stealth", "oval"] | None = None
    effect: (
        Literal[
            "none",
            "no_shadow",
            "shadow_bottom_right",
            "shadow_center",
            "shadow_bottom",
            "glow_blue",
            "glow_orange",
        ]
        | None
    ) = None
    text: str | None = None
    text_line: str | None = None
    text_line_width: float | None = None
    text_effect: (
        Literal[
            "none",
            "no_shadow",
            "shadow_bottom_right",
            "shadow_center",
            "shadow_bottom",
            "glow_blue",
            "glow_orange",
        ]
        | None
    ) = None
    text_reflection: bool | None = None


def _styles_text(params: ObjectStyleParams) -> bool:
    given = (params.text, params.text_line, params.text_line_width, params.text_effect)
    return any(v is not None for v in (*given, params.text_reflection))


def shape_paragraphs(item: Any) -> list[Paragraph]:
    """The paragraphs of a shape's text, those in its tables included."""
    found: list[Paragraph] = []

    def visit(block: Any, *_where: Any) -> None:
        if isinstance(block, Paragraph):
            found.append(block)

    if getattr(item, "story", None) is not None:
        walk(item.story, visit)
    return found


def _style_run(r_pr: RunProperties, params: ObjectStyleParams) -> None:
    fx = dict(r_pr.w14 or {})
    now = text_effects.text_effects(fx)
    if params.text is not None:
        r_pr.color = params.text.lstrip("#").upper()
        fx.pop("textFill", None)  # a plain colour takes the place of a gradient
    if params.text_line == "none":
        fx.pop("textOutline", None)
    elif params.text_line is not None or params.text_line_width is not None:
        line = now.get("line") or {"color": "#000000", "width": text_effects.OUTLINE_WIDTH}
        fx["textOutline"] = text_effects.outline_xml(
            params.text_line or line["color"], params.text_line_width or line["width"]
        )
    if params.text_effect is not None:
        shadow, glow = effect_parts(params.text_effect, now.get("glow"))
        for name, value, build in (
            ("shadow", shadow, text_effects.shadow_xml),
            ("glow", glow, text_effects.glow_xml),
        ):
            fx.pop(name, None)
            if value:
                fx[name] = build(value)
    if params.text_reflection is not None:
        fx.pop("reflection", None)
        if params.text_reflection:
            fx["reflection"] = text_effects.reflection_xml()
    r_pr.w14 = fx or None


def _style_text(item: ShapeItem, params: ObjectStyleParams) -> None:
    """Colour, outline and effects of all the text of a shape."""
    paras = shape_paragraphs(item)
    if not paras:
        return
    for para in paras:
        for run in para.runs:
            if run.t in ("text", "ruby", "eq", "sym"):
                _style_run(run.r_pr, params)
    invalidate_shape_text(item)
    item._story_edited = True  # type: ignore[attr-defined]  # the writer saves the new text


def is_line(item: Any) -> bool:
    """Whether ``item`` is a line or connector, which can have arrowheads."""
    return isinstance(item, ShapeItem) and item.geometry in OPEN_GEOMETRIES


def _set_line(item: Any, params: ObjectStyleParams) -> None:
    line = getattr(item, "line", None)
    was_visible = line is not None and line.visible
    line = copy.copy(line) if line is not None else DmlLine(color="#000000", width=0.75)
    aspects = []
    if params.line == "none":
        line.visible = False
        aspects.append(LINE_COLOR)
    else:
        line.visible = True
        if not was_visible:  # a line that was hidden needs all of it written
            aspects += [LINE_COLOR, LINE_WIDTH]
            line.width = line.width or 0.75
        if params.line is not None:
            line.color = params.line.upper()
            aspects.append(LINE_COLOR)
        if params.line_width is not None:
            line.width = params.line_width
            aspects.append(LINE_WIDTH)
        if params.line_dash is not None:
            line.dash, line.custom_dash = params.line_dash, None
            aspects.append(LINE_DASH)
        if params.arrows is not None and is_line(item):
            line.head, line.tail = arrow_ends(params.arrows)
            aspects.append(LINE_ENDS)
    item.line = line
    mark_raw_edit(item, *aspects)


def style_objects(session: DocumentSession, params: ObjectStyleParams) -> dict[str, Any]:
    q = quire(session)
    items = _items(q, params.objects)
    outline = (params.line, params.line_width, params.line_dash)
    if not _styles_text(params) and all(
        v is None for v in (params.fill, params.arrows, params.effect, *outline)
    ):
        raise _invalid(
            "say what to change: fill, line, line_width, line_dash, arrows, effect or text"
        )
    if params.arrows is not None and not any(is_line(i) for i in items):
        raise _invalid("only lines and connectors have arrowheads")
    if params.fill is not None:
        _color(params.fill, "fill")
        if not any(isinstance(i, ShapeItem) for i in items):
            raise _invalid("only shapes and text boxes have a fill")
    if params.line is not None:
        _color(params.line, "line")
    if params.text is not None and _HEX.fullmatch(params.text) is None:
        raise _invalid(f'text must be "#RRGGBB", not {params.text!r}')
    if params.text_line is not None:
        _color(params.text_line, "text_line")
    if params.text_line_width is not None and not 0 < params.text_line_width <= MAX_SIDE:
        raise _invalid("text_line_width must be more than 0 points")
    if params.line_width is not None and not 0 < params.line_width <= MAX_SIDE:
        raise _invalid("line_width must be more than 0 points")
    if any(object_kind(i) in ("group", "chart", "embedded") for i in items):
        raise _invalid("a group, a chart or an embedded object cannot be restyled as a whole")

    def mutate() -> None:
        for item in items:
            if params.fill is not None and isinstance(item, ShapeItem):
                solid = params.fill != "none"
                item.fill = (
                    DmlFill(kind="solid", color=params.fill.upper())
                    if solid
                    else DmlFill(kind="none")
                )
                mark_raw_edit(item, FILL)
            if any(v is not None for v in outline) or (params.arrows is not None and is_line(item)):
                _set_line(item, params)
            if params.effect is not None:
                raw = dict(item.raw_data or {})
                shadow, glow = effect_parts(params.effect, raw.get("glow"))
                for key, value in (("shadow", shadow), ("glow", glow)):
                    raw.pop(key, None)
                    if value is not None:
                        raw[key] = value
                raw.pop("inner_shadow", None)
                item.raw_data = raw
                item.shadow = False  # type: ignore[attr-defined]  # the Shadow button's flag
                mark_raw_edit(item, EFFECTS)
                _written_from_model(item)
            if _styles_text(params) and isinstance(item, ShapeItem):
                _style_text(item, params)

    q.edit(mutate, "设置对象格式")
    return {"objects": params.objects}


@dataclass
class AlignObjectTextParams:
    """Put the text of shapes at the ``vertical`` top, center or bottom of the shape."""

    objects: list[int]
    vertical: Literal["top", "center", "bottom"]


def align_object_text(session: DocumentSession, params: AlignObjectTextParams) -> dict[str, Any]:
    q = quire(session)
    items = [i for i in _items(q, params.objects) if object_kind(i) in ("shape", "text_box")]
    if not items:
        raise _invalid("none of the objects holds text")
    anchor = {"top": "t", "center": "ctr", "bottom": "b"}[params.vertical]

    def mutate() -> bool:
        changed = False
        for item in items:
            name, value = (
                ("v_anchor", anchor)
                if isinstance(item, ShapeItem)
                else ("vertical_align", params.vertical)
            )
            if getattr(item, name) != value:
                setattr(item, name, value)
                mark_raw_edit(item, TEXT_ANCHOR)
                _written_from_model(item)
                changed = True
        return changed

    q.edit(mutate, "对齐文本")
    return {"vertical": params.vertical}


# -- pictures -------------------------------------------------------------------------------


def picture_bytes(q: QuireSession, item: PictureItem) -> bytes | None:
    """The stored bytes of a picture, new or from the opened file."""
    raw = item.raw_data if isinstance(item.raw_data, dict) else {}
    data = raw.get("bytes")
    if data:
        return bytes(data)
    package = getattr(q.document, "_source_pkg", None)
    if package is not None and item.image_part and package.has_part(item.image_part):
        return bytes(package.read_part(item.image_part))
    return None


def _show_bytes(item: PictureItem, data: bytes, ext: str) -> None:
    """Make ``item`` show ``data``; the part name keeps caches from mixing pictures up."""
    gone = ("pixmap", "image", PICTURE_SOURCE_KEY, PICTURE_EFFECTS_KEY)
    raw = {k: v for k, v in (item.raw_data or {}).items() if k not in gone}
    item.raw_data = {**raw, "bytes": data, "ext": ext}
    item.image_part = f"word/media/{hashlib.sha256(data).hexdigest()[:16]}.{ext}"
    mark_raw_edit(item, PICTURE)


@dataclass
class ChangePictureParams:
    """Show the picture file at ``path`` in place of picture ``object``.

    The new picture takes the width of the old one; its place, border and effects stay.
    """

    object: int
    path: str


def change_picture(session: DocumentSession, params: ChangePictureParams) -> dict[str, Any]:
    from atboffice.modules.writer.picture_decode import decode_picture

    q = quire(session)
    (item,) = _items(q, [params.object])
    if not is_picture(item):
        raise _invalid(f"object {params.object} is not a picture", object=params.object)
    assert isinstance(item, PictureItem)
    path = Path(params.path).expanduser()
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise _invalid(f"cannot read {path.name}: {exc.strerror or exc}", path=str(path)) from exc
    decoded = decode_picture(data, path.suffix)
    if decoded is None or decoded.width_pt <= 0:
        raise _invalid(f"{path.name} is not a picture Quire can show", path=str(path))

    def mutate() -> None:
        _show_bytes(item, decoded.data, decoded.ext)
        item.crop = Crop()
        item.natural_width, item.natural_height = decoded.width_pt, decoded.height_pt
        item.height = round(item.width * decoded.height_pt / decoded.width_pt, 2)
        item.alt_text = path.stem

    q.edit(mutate, "更改图片")
    return {"object": params.object, "width": item.width, "height": item.height}


@dataclass
class CompressPicturesParams:
    """Store pictures at ``ppi`` for the size they are shown at.

    ``objects`` left out means every picture of the document. ``delete_cropped`` also
    drops the parts that cropping hides. A picture that would not get clearly smaller,
    or that is a drawing (EMF, WMF), is left alone.
    """

    objects: list[int] | None = None
    ppi: int = 150
    delete_cropped: bool = True


def compress_pictures(session: DocumentSession, params: CompressPicturesParams) -> dict[str, Any]:
    from atboffice.modules.presentation.tools.picture_effects import compress

    q = quire(session)
    if not 50 <= params.ppi <= 1000:
        raise _invalid("ppi must be 50..1000")
    doc = fresh(q.document)
    if params.objects is None:
        candidates = [item for _p, item in anchored_objects(doc)]
    else:
        candidates = _items(q, params.objects)
    pictures = [i for i in candidates if is_picture(i) and isinstance(i, PictureItem)]
    if params.objects is not None and not pictures:
        raise _invalid("none of the objects is a picture")

    smaller: list[tuple[PictureItem, bytes, str, int, bool]] = []
    for item in pictures:
        data = picture_bytes(q, item)
        if data is None or item.image_part.lower().endswith((".emf", ".wmf")):
            continue
        crop = item.crop
        sides = {"l": crop.left, "t": crop.top, "r": crop.right, "b": crop.bottom}
        cut = params.delete_cropped and any(sides.values()) and min(sides.values()) >= 0
        # Uncropped, the whole picture is larger than the part that shows.
        wide = 1.0 if cut else max(0.05, 1.0 - max(0.0, crop.left) - max(0.0, crop.right))
        high = 1.0 if cut else max(0.05, 1.0 - max(0.0, crop.top) - max(0.0, crop.bottom))
        try:
            result = compress(
                data, item.width / wide, item.height / high, params.ppi, sides if cut else None
            )
        except ValueError:
            logger.warning("Could not decode %s to compress it", item.image_part, exc_info=True)
            continue
        if result is not None:
            smaller.append((item, *result, len(data) - len(result[0]), cut))

    def mutate() -> bool:
        for item, data, ext, _saved, cut in smaller:
            _show_bytes(item, data, ext)
            if cut:
                item.crop = Crop()
        return bool(smaller)

    q.edit(mutate, "压缩图片")
    return {"pictures": len(smaller), "saved_bytes": sum(row[3] for row in smaller)}


def commands() -> list[CommandSpec]:
    rows: tuple[tuple[str, str, Any, type, str], ...] = (
        (
            "quire.object.set_size",
            "大小",
            set_object_size,
            ObjectSizeParams,
            "Set the width and height of drawing objects.",
        ),
        (
            "quire.object.style",
            "设置对象格式",
            style_objects,
            ObjectStyleParams,
            "Set the fill, outline, border, arrows and effects of shapes and pictures.",
        ),
        (
            "quire.object.align_text",
            "对齐文本",
            align_object_text,
            AlignObjectTextParams,
            "Align the text inside shapes and text boxes vertically.",
        ),
        (
            "quire.picture.change",
            "更改图片",
            change_picture,
            ChangePictureParams,
            "Replace a picture with another file, keeping its place and format.",
        ),
        (
            "quire.picture.compress",
            "压缩图片",
            compress_pictures,
            CompressPicturesParams,
            "Store pictures at a lower resolution to make the file smaller.",
        ),
    )
    return [
        CommandSpec(
            name=name,
            label=label,
            run=run,
            params_model=model,
            kind=WRITER,
            summary=summary,
            scope="blocks",
        )
        for name, label, run, model, summary in rows
    ]
