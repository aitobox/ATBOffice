# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``ledger.picture.*`` and ``ledger.object.set_hyperlink``: pictures and shapes (#847, #852).

Corrections, colours and artistic effects change the picture's pixels. The picture as it
was is kept with the object while the workbook is open, so each setting is applied to the
original and Reset Picture brings it back.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from atboffice.control.commands import ERROR_INVALID_PARAMS, CommandError, CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.core.i18n import safe_tr
from atboffice.modules.spreadsheet.commands._common import ledger, sheet_of
from atboffice.modules.spreadsheet.commands.protection import check_sheet
from atboffice.modules.spreadsheet.commands.session import SPREADSHEET
from atboffice.modules.spreadsheet.models.floating_object import (
    object_sheet_rect,
    rotate_object,
    set_object_sheet_rect,
)


@dataclass
class ChangePictureParams:
    """Show another picture in a picture object, keeping its place.

    The new picture keeps its own proportions inside the old one's frame.

    Attributes:
        object_id: The picture's id on its sheet.
        path: A PNG, JPEG, GIF or BMP file.
        sheet: Sheet name; the active sheet when omitted.
    """

    object_id: int
    path: str
    sheet: str | None = None


@dataclass
class ChangeShapeParams:
    """Edit Shape: give a shape another outline. Its place, text and format stay.

    Attributes:
        object_id: The shape's id on its sheet.
        shape: The DrawingML preset, such as ``ellipse``, ``diamond`` or ``star5``.
        sheet: Sheet name; the active sheet when omitted.
    """

    object_id: int
    shape: str
    sheet: str | None = None


#: Shapes Edit Shape offers.
SHAPES = (
    "rect",
    "roundRect",
    "ellipse",
    "triangle",
    "rtTriangle",
    "diamond",
    "parallelogram",
    "trapezoid",
    "pentagon",
    "hexagon",
    "octagon",
    "plus",
    "star5",
    "rightArrow",
    "leftArrow",
    "upArrow",
    "downArrow",
    "chevron",
    "wedgeRectCallout",
    "wedgeEllipseCallout",
    "cloud",
    "heart",
)
#: Object kinds that are drawn as a closed outline.
SHAPE_KINDS = ("rect", "roundRect", "oval", "arrow", "textbox", "shape")


#: Colour choices of Picture Tools > Color.
RECOLORS = ("grayscale", "sepia", "washout", "black_white")


@dataclass
class AdjustPictureParams:
    """Corrections, Color and Artistic Effects. A setting left as None stays as it is.

    Attributes:
        object_id: The picture's id on its sheet.
        brightness: -100 (black) to 100 (white); 0 is the picture's own.
        contrast: -100 (flat grey) to 100; 0 is the picture's own.
        recolor: ``grayscale``, ``sepia``, ``washout``, ``black_white``, or empty for none.
        effect: ``blur``, ``soften``, ``mosaic``, ``pencil``, ``photocopy``, or empty.
        remove_background: Make the area round the subject transparent.
        sheet: Sheet name; the active sheet when omitted.
    """

    object_id: int
    brightness: int | None = None
    contrast: int | None = None
    recolor: str | None = None
    effect: str | None = None
    remove_background: bool | None = None
    sheet: str | None = None


@dataclass
class CropPictureParams:
    """Crop: hide parts at the edges of a picture, the rest keeping its size and place.

    Attributes:
        object_id: The picture's id on its sheet.
        left: Percent of the whole picture's width to cut from the left.
        top: Percent of the whole picture's height to cut from the top.
        right: Percent to cut from the right.
        bottom: Percent to cut from the bottom.
        sheet: Sheet name; the active sheet when omitted.
    """

    object_id: int
    left: float = 0.0
    top: float = 0.0
    right: float = 0.0
    bottom: float = 0.0
    sheet: str | None = None


#: Where Picture Layout puts the caption.
CAPTION_LAYOUTS = ("below", "overlay", "right")


@dataclass
class CaptionPictureParams:
    """Picture Layout: group a picture with a caption.

    Attributes:
        object_id: The picture's id on its sheet.
        layout: ``below`` the picture, ``overlay`` on its lower edge, or ``right`` of it.
        text: The caption; the picture's name when empty.
        sheet: Sheet name; the active sheet when omitted.
    """

    object_id: int
    layout: str = "below"
    text: str = ""
    sheet: str | None = None


@dataclass
class CompressPictureParams:
    """Compress Pictures: store no more pixels than the picture's size needs.

    Attributes:
        object_id: The picture's id on its sheet; every picture of the sheet when omitted.
        ppi: Pixels per inch to keep (220 print, 150 screen, 96 e-mail).
        delete_cropped: Also forget the picture as it was, so that what is cropped away
            cannot be brought back.
        sheet: Sheet name; the active sheet when omitted.
    """

    object_id: int | None = None
    ppi: int = 150
    delete_cropped: bool = True
    sheet: str | None = None


@dataclass
class PictureParams:
    """One picture.

    Attributes:
        object_id: The picture's id on its sheet.
        sheet: Sheet name; the active sheet when omitted.
    """

    object_id: int
    sheet: str | None = None


@dataclass
class ObjectHyperlinkParams:
    """Link a picture, shape, chart or group, or remove its link.

    Attributes:
        object_id: The object's id on its sheet.
        target: Web address, mail address or file; empty for a place in the workbook.
        location: Place in the workbook (``Sheet2!A1``). With no target and no
            location the link is removed.
        tooltip: ScreenTip shown over the object.
        sheet: Sheet name; the active sheet when omitted.
    """

    object_id: int
    target: str = ""
    location: str = ""
    tooltip: str = ""
    sheet: str | None = None


def _drawing(sheet: Any, object_id: int) -> Any:
    for obj in sheet.drawings:
        if obj.id == object_id:
            return obj
    raise CommandError(
        ERROR_INVALID_PARAMS,
        f"No object {object_id} on sheet {sheet.name!r}",
        detail={"object_id": object_id, "objects": [o.id for o in sheet.drawings]},
    )


def _record(
    session: DocumentSession, sheet: Any, object_id: int, label: str, attrs: dict[str, Any]
) -> None:
    """Set ``attrs`` on the object as one undo step."""
    record_all(session, sheet, label, {object_id: attrs})


def record_all(
    session: DocumentSession, sheet: Any, label: str, values: dict[int, dict[str, Any]]
) -> None:
    """Set the attributes of objects (id -> name -> value) as one undo step.

    Undo of another step may put copies of the drawings back, so each run looks the
    objects up again.
    """
    before = {
        object_id: {name: getattr(_drawing(sheet, object_id), name) for name in attrs}
        for object_id, attrs in values.items()
    }

    def put(state: dict[int, dict[str, Any]]) -> Callable[[], None]:
        def run() -> None:
            for object_id, attrs in state.items():
                target = _drawing(sheet, object_id)
                for name, value in attrs.items():
                    setattr(target, name, value)
            sheet.drawings.sort(key=lambda o: o.z_index)  # the order a file lists them in
            sheet.dirty = True

        return run

    if before == values:
        return
    put(values)()
    ledger(session).record_change("drawing", put(before), put(values), label=safe_tr(label))


def _picture(session: DocumentSession, object_id: int, sheet_name: str | None) -> tuple[Any, Any]:
    """The (sheet, picture) to edit; refused on a protected sheet and for other objects."""
    sheet = sheet_of(session, sheet_name)
    check_sheet(sheet, "objects")
    obj = _drawing(sheet, object_id)
    if obj.kind != "image" or not obj.image_data:
        raise CommandError(
            ERROR_INVALID_PARAMS,
            f"Object {object_id} is not a picture",
            detail={"object_id": object_id, "kind": obj.kind},
        )
    return sheet, obj


def _fitted_frame(sheet: Any, obj: Any, data: bytes) -> dict[str, Any]:
    """The anchors of ``obj``'s frame, shrunk to the proportions of the picture ``data``."""
    from PySide6.QtGui import QImage

    image = QImage.fromData(data)
    x, y, w, h = object_sheet_rect(obj, sheet.geometry)
    if image.isNull() or not obj.lock_aspect or w <= 0 or h <= 0:
        return {}
    scale = min(w / image.width(), h / image.height())
    fitted = obj.clone()
    set_object_sheet_rect(
        fitted, sheet.geometry, x, y, round(image.width() * scale), round(image.height() * scale)
    )
    return _anchors(fitted)


def change_shape(session: DocumentSession, params: ChangeShapeParams) -> dict[str, Any]:
    """Body of ``ledger.object.change_shape``."""
    sheet = sheet_of(session, params.sheet)
    check_sheet(sheet, "objects")
    obj = _drawing(sheet, params.object_id)
    if params.shape not in SHAPES:
        raise CommandError(
            ERROR_INVALID_PARAMS,
            f"shape must be one of {', '.join(SHAPES)}, not {params.shape!r}",
            detail={"shape": params.shape},
        )
    if obj.kind not in SHAPE_KINDS:
        raise CommandError(
            ERROR_INVALID_PARAMS,
            safe_tr("此对象没有可以更改的形状。"),
            detail={"object_id": obj.id, "kind": obj.kind},
        )
    kind = "textbox" if obj.kind == "textbox" else "shape"
    attrs = {"kind": kind, "geometry": params.shape, "geometry_adj": {}, "custom_path": None}
    _record(session, sheet, obj.id, "编辑形状", attrs)
    return {"sheet": sheet.name, "object_id": obj.id, "shape": params.shape}


def change_picture(session: DocumentSession, params: ChangePictureParams) -> dict[str, Any]:
    """Body of ``ledger.picture.change``."""
    from atboffice.modules.spreadsheet.models.sheet_background import image_mime

    sheet, obj = _picture(session, params.object_id, params.sheet)
    try:
        data = Path(params.path).read_bytes()
    except OSError as exc:
        raise CommandError(
            ERROR_INVALID_PARAMS,
            safe_tr("无法读取图片文件：{0}").format(str(exc)),
            detail={"path": params.path, "error": str(exc)},
        ) from exc
    mime = image_mime(data)
    if mime is None:
        raise CommandError(
            ERROR_INVALID_PARAMS,
            safe_tr("所选文件不是可识别的图片格式。"),
            detail={"path": params.path},
        )
    values = {
        "image_data": data,
        "image_mime": mime,
        "image_original": None,
        "image_adjust": {},
        **_fitted_frame(sheet, obj, data),
    }
    _record(session, sheet, obj.id, "更改图片", values)
    return {"sheet": sheet.name, "object_id": obj.id, "mime": mime}


def _unreadable(object_id: int) -> CommandError:
    return CommandError(
        ERROR_INVALID_PARAMS,
        safe_tr("此图片的格式无法调整。"),
        detail={"object_id": object_id},
    )


def adjust_picture(session: DocumentSession, params: AdjustPictureParams) -> dict[str, Any]:
    """Body of ``ledger.picture.adjust``."""
    from atboffice.modules.presentation.tools.picture_effects import ARTISTIC_EFFECTS

    sheet, obj = _picture(session, params.object_id, params.sheet)
    settings = dict(obj.image_adjust)
    for name, allowed in (("recolor", RECOLORS), ("effect", tuple(ARTISTIC_EFFECTS))):
        value = getattr(params, name)
        if value and value not in allowed:
            raise CommandError(
                ERROR_INVALID_PARAMS,
                f"{name} must be one of {', '.join(allowed)}, not {value!r}",
                detail={name: value, "allowed": list(allowed)},
            )
        if value is not None:
            settings[name] = value
    for name in ("brightness", "contrast"):
        value = getattr(params, name)
        if value is not None:
            settings[name] = max(-100, min(100, int(value)))
    if params.remove_background is not None:
        settings["remove_background"] = params.remove_background
    settings = {name: value for name, value in settings.items() if value}
    values = _with_adjustments(obj, settings)
    _record(session, sheet, obj.id, "调整图片", {**values, "image_adjust": settings})
    return {"sheet": sheet.name, "object_id": obj.id, "adjust": settings}


def _with_adjustments(obj: Any, settings: dict[str, Any]) -> dict[str, Any]:
    """The picture fields of ``obj`` with ``settings`` applied to its own picture."""
    from atboffice.modules.spreadsheet.tools.picture_adjust import adjusted

    if not settings:
        return _original_picture(obj)
    original = obj.image_original or obj.image_data
    try:
        data = adjusted(original, settings)
    except ValueError as exc:
        if settings.get("remove_background") and "background" in str(exc):
            raise CommandError(
                ERROR_INVALID_PARAMS,
                safe_tr("在此图片中找不到可删除的背景。"),
                detail={"object_id": obj.id},
            ) from None
        raise _unreadable(obj.id) from None
    return {"image_data": data, "image_mime": "image/png", "image_original": original}


def _cropped_frame(sheet: Any, obj: Any, crop: tuple[float, ...]) -> dict[str, Any]:
    """The anchors of ``obj`` when ``crop`` replaces its crop and the rest keeps its scale."""
    old = tuple(obj.image_adjust.get("crop") or (0.0, 0.0, 0.0, 0.0))
    if old == crop:
        return {}
    x, y, w, h = object_sheet_rect(obj, sheet.geometry)
    full_w, full_h = w / (1 - old[0] - old[2]), h / (1 - old[1] - old[3])
    framed = obj.clone()
    set_object_sheet_rect(
        framed,
        sheet.geometry,
        round(x + (crop[0] - old[0]) * full_w),
        round(y + (crop[1] - old[1]) * full_h),
        max(1, round((1 - crop[0] - crop[2]) * full_w)),
        max(1, round((1 - crop[1] - crop[3]) * full_h)),
    )
    return _anchors(framed)


def _anchors(obj: Any) -> dict[str, Any]:
    names = ("from_point", "to_point", "abs_rect", "anchor_resolved", "xfrm_size")
    return {name: getattr(obj, name) for name in names}


def crop_picture(session: DocumentSession, params: CropPictureParams) -> dict[str, Any]:
    """Body of ``ledger.picture.crop``."""
    sheet, obj = _picture(session, params.object_id, params.sheet)
    sides = {name: float(getattr(params, name)) for name in ("left", "top", "right", "bottom")}
    crop = tuple(value / 100.0 for value in sides.values())
    if min(crop) < 0 or crop[0] + crop[2] > 0.99 or crop[1] + crop[3] > 0.99:
        raise CommandError(
            ERROR_INVALID_PARAMS,
            safe_tr("裁剪量必须为 0 到 99%，并且两侧之和小于 100%。"),
            detail=sides,
        )
    settings = {name: value for name, value in obj.image_adjust.items() if name != "crop"}
    if any(crop):
        settings["crop"] = list(crop)
    values = {
        **_with_adjustments(obj, settings),
        **_cropped_frame(sheet, obj, crop),
        "image_adjust": settings,
    }
    _record(session, sheet, obj.id, "裁剪图片", values)
    return {"sheet": sheet.name, "object_id": obj.id, "crop": sides}


def caption_picture(session: DocumentSession, params: CaptionPictureParams) -> dict[str, Any]:
    """Body of ``ledger.picture.caption``."""
    from atboffice.modules.spreadsheet.models.floating_object import AnchorType, FloatingObject

    sheet, obj = _picture(session, params.object_id, params.sheet)
    if params.layout not in CAPTION_LAYOUTS:
        raise CommandError(
            ERROR_INVALID_PARAMS,
            f"layout must be one of {', '.join(CAPTION_LAYOUTS)}, not {params.layout!r}",
            detail={"layout": params.layout},
        )
    x, y, w, h = object_sheet_rect(obj, sheet.geometry)
    band = max(24, min(48, round(h * 0.2)))
    cx, cy, cw, ch = x, y + h, w, band
    if params.layout == "overlay":
        cy = y + max(0, h - band)
    elif params.layout == "right":
        cx, cy, cw, ch = x + w, y, max(90, round(w * 0.6)), h
    gw, gh = max(x + w, cx + cw) - x, max(y + h, cy + ch) - y
    dark = params.layout == "overlay"
    first = max(o.id for o in sheet.drawings) + 1
    caption = FloatingObject(
        id=first,
        name=safe_tr("标题"),
        kind="textbox",
        text=params.text or obj.name,
        text_color="#FFFFFF" if dark else "#000000",
        text_align="center",
        text_valign="center",
        fill_type="solid" if dark else "none",
        fill_color="#000000",
        fill_alpha=0.55 if dark else 1.0,
        line_visible=False,
        z_index=obj.z_index + 1,
        group_frac=((cx - x) / gw, (cy - y) / gh, cw / gw, ch / gh),
    )
    with ledger(session).structure_edit("picture_layout", label=safe_tr("图片版式")):
        index = next(i for i, o in enumerate(sheet.drawings) if o.id == obj.id)
        picture = obj.clone()
        picture.group_frac = (0.0, 0.0, w / gw, h / gh)
        sheet.drawings[index] = FloatingObject(
            id=first + 1,
            name=safe_tr("组合 {0}").format(first + 1),
            kind="group",
            fill_type="none",
            line_visible=False,
            anchor_type=AnchorType.ABSOLUTE,
            abs_rect=(x, y, gw, gh),
            z_index=obj.z_index,
            children=[picture, caption],
        )
        sheet.dirty = True
    return {"sheet": sheet.name, "group": first + 1}


def _original_picture(obj: Any) -> dict[str, Any]:
    """The picture as it was before any adjustment."""
    from atboffice.modules.spreadsheet.models.sheet_background import image_mime

    if obj.image_original is None:
        return {}
    mime = image_mime(obj.image_original) or obj.image_mime
    return {"image_data": obj.image_original, "image_mime": mime, "image_original": None}


def reset_picture(session: DocumentSession, params: PictureParams) -> dict[str, Any]:
    """Body of ``ledger.picture.reset``: no adjustments, border, effects, turn or flip."""
    sheet, obj = _picture(session, params.object_id, params.sheet)
    upright = obj.clone()
    for name, value in _cropped_frame(sheet, obj, (0.0, 0.0, 0.0, 0.0)).items():
        setattr(upright, name, value)
    if upright.rotation:
        rotate_object(upright, sheet.geometry, 0.0)
    values = {
        **_original_picture(obj),
        **_anchors(upright),
        "image_adjust": {},
        "line_visible": False,
        "shadow": None,
        "glow": None,
        "rotation": 0.0,
        "flip_h": False,
        "flip_v": False,
    }
    _record(session, sheet, obj.id, "重设图片", values)
    return {"sheet": sheet.name, "object_id": obj.id}


def compress_picture(session: DocumentSession, params: CompressPictureParams) -> dict[str, Any]:
    """Body of ``ledger.picture.compress``."""
    from atboffice.modules.presentation.tools.picture_effects import compress

    if not 36 <= params.ppi <= 1200:
        raise CommandError(
            ERROR_INVALID_PARAMS, "ppi must be from 36 to 1200", detail={"ppi": params.ppi}
        )
    if params.object_id is not None:
        sheet, one = _picture(session, params.object_id, params.sheet)
        pictures = [one]
    else:
        sheet = sheet_of(session, params.sheet)
        check_sheet(sheet, "objects")
        pictures = [o for o in sheet.drawings if o.kind == "image" and o.image_data]
    before = sum(len(o.image_data) for o in pictures)
    values: dict[int, dict[str, Any]] = {}
    for obj in pictures:
        _x, _y, w, h = object_sheet_rect(obj, sheet.geometry)
        crop = obj.source_crop
        cut = None
        if crop is not None and params.delete_cropped and min(crop) >= 0:
            cut = dict(zip("ltrb", crop, strict=True))
        elif crop is not None:  # the whole picture stays, larger than its frame
            w, h = w / (1 - crop[0] - crop[2]), h / (1 - crop[1] - crop[3])
        try:
            smaller = compress(obj.image_data, w * 0.75, h * 0.75, params.ppi, cut)
        except ValueError:
            if params.object_id is None:
                continue  # leave a picture that cannot be decoded, such as an EMF
            raise _unreadable(obj.id) from None
        if smaller is None:
            continue
        data, ext = smaller
        values[obj.id] = {
            "image_data": data,
            "image_mime": "image/jpeg" if ext == "jpg" else "image/png",
        }
        if params.delete_cropped and (
            crop is None or cut
        ):  # what compressing leaves out is gone, as in Excel
            values[obj.id] |= {"image_original": None, "image_adjust": {}}
    if values:
        record_all(session, sheet, "压缩图片", values)
    return {
        "sheet": sheet.name,
        "object_id": params.object_id,
        "bytes_before": before,
        "bytes_after": sum(len(o.image_data) for o in pictures),
    }


def set_object_hyperlink(session: DocumentSession, params: ObjectHyperlinkParams) -> dict[str, Any]:
    """Body of ``ledger.object.set_hyperlink``."""
    sheet = sheet_of(session, params.sheet)
    check_sheet(sheet, "objects")
    link: dict[str, str] | None = None
    if params.target or params.location:
        link = {
            "target": params.target,
            "location": params.location,
            "tooltip": params.tooltip,
        }
    _record(session, sheet, params.object_id, "超链接", {"hyperlink": link})
    return {"sheet": sheet.name, "object_id": params.object_id, "hyperlink": link}


def commands() -> list[CommandSpec]:
    """The picture and object commands."""
    return [
        CommandSpec(
            name="ledger.picture.change",
            label="更改图片",
            run=change_picture,
            params_model=ChangePictureParams,
            kind=SPREADSHEET,
            summary="用另一个图片文件替换图片，位置和大小不变",
        ),
        CommandSpec(
            name="ledger.picture.adjust",
            label="调整图片",
            run=adjust_picture,
            params_model=AdjustPictureParams,
            kind=SPREADSHEET,
            summary="调整图片的亮度、对比度、颜色和艺术效果",
        ),
        CommandSpec(
            name="ledger.picture.crop",
            label="裁剪图片",
            run=crop_picture,
            params_model=CropPictureParams,
            kind=SPREADSHEET,
            summary="按百分比裁去图片的边缘，其余部分大小和位置不变",
        ),
        CommandSpec(
            name="ledger.picture.caption",
            label="图片版式",
            run=caption_picture,
            params_model=CaptionPictureParams,
            kind=SPREADSHEET,
            summary="为图片添加标题并与图片组合",
        ),
        CommandSpec(
            name="ledger.picture.compress",
            label="压缩图片",
            run=compress_picture,
            params_model=CompressPictureParams,
            kind=SPREADSHEET,
            summary="按显示大小降低图片分辨率以减小文件",
        ),
        CommandSpec(
            name="ledger.picture.reset",
            label="重设图片",
            run=reset_picture,
            params_model=PictureParams,
            kind=SPREADSHEET,
            summary="取消对图片的调整、边框、效果、旋转和翻转",
        ),
        CommandSpec(
            name="ledger.object.change_shape",
            label="编辑形状",
            run=change_shape,
            params_model=ChangeShapeParams,
            kind=SPREADSHEET,
            summary="把形状改为另一种形状，位置、文字和格式不变",
        ),
        CommandSpec(
            name="ledger.object.set_hyperlink",
            label="超链接",
            run=set_object_hyperlink,
            params_model=ObjectHyperlinkParams,
            kind=SPREADSHEET,
            summary="为图片、形状、图表或组合添加或删除超链接",
        ),
    ]
