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
        sheet: Sheet name; the active sheet when omitted.
    """

    object_id: int
    brightness: int | None = None
    contrast: int | None = None
    recolor: str | None = None
    effect: str | None = None
    sheet: str | None = None


@dataclass
class CompressPictureParams:
    """Compress Pictures: store no more pixels than the picture's size needs.

    Attributes:
        object_id: The picture's id on its sheet.
        ppi: Pixels per inch to keep (220 print, 150 screen, 96 e-mail).
        sheet: Sheet name; the active sheet when omitted.
    """

    object_id: int
    ppi: int = 150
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
    """Set ``attrs`` on the object as one undo step.

    Undo of another step may put copies of the drawings back, so each run looks the
    object up again.
    """
    obj = _drawing(sheet, object_id)
    before = {name: getattr(obj, name) for name in attrs}

    def put(values: dict[str, Any]) -> Callable[[], None]:
        def run() -> None:
            target = _drawing(sheet, object_id)
            for name, value in values.items():
                setattr(target, name, value)
            sheet.dirty = True

        return run

    if before == attrs:
        return
    put(attrs)()
    ledger(session).record_change("drawing", put(before), put(attrs), label=safe_tr(label))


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
    return {
        name: getattr(fitted, name)
        for name in ("from_point", "to_point", "abs_rect", "anchor_resolved")
    }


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
    from atboffice.modules.spreadsheet.tools.picture_adjust import adjusted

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
    settings = {name: value for name, value in settings.items() if value}
    original = obj.image_original or obj.image_data
    values: dict[str, Any]
    if settings:
        try:
            data = adjusted(original, settings)
        except ValueError:
            raise _unreadable(obj.id) from None
        values = {"image_data": data, "image_mime": "image/png", "image_original": original}
    else:
        values = _original_picture(obj)
    _record(session, sheet, obj.id, "调整图片", {**values, "image_adjust": settings})
    return {"sheet": sheet.name, "object_id": obj.id, "adjust": settings}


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
    values = {
        **_original_picture(obj),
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

    sheet, obj = _picture(session, params.object_id, params.sheet)
    if not 36 <= params.ppi <= 1200:
        raise CommandError(
            ERROR_INVALID_PARAMS, "ppi must be from 36 to 1200", detail={"ppi": params.ppi}
        )
    _x, _y, w, h = object_sheet_rect(obj, sheet.geometry)
    before = len(obj.image_data)
    try:
        smaller = compress(obj.image_data, w * 0.75, h * 0.75, params.ppi, None)
    except ValueError:
        raise _unreadable(obj.id) from None
    if smaller is not None:
        data, ext = smaller
        values = {
            "image_data": data,
            "image_mime": "image/jpeg" if ext == "jpg" else "image/png",
            "image_original": None,  # what compressing leaves out is gone, as in Excel
            "image_adjust": {},
        }
        _record(session, sheet, obj.id, "压缩图片", values)
    return {
        "sheet": sheet.name,
        "object_id": obj.id,
        "bytes_before": before,
        "bytes_after": len(obj.image_data),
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
            name="ledger.object.set_hyperlink",
            label="超链接",
            run=set_object_hyperlink,
            params_model=ObjectHyperlinkParams,
            kind=SPREADSHEET,
            summary="为图片、形状、图表或组合添加或删除超链接",
        ),
    ]
