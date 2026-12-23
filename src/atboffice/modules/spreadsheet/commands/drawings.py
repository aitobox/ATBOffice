# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``ledger.picture.change`` and ``ledger.object.set_hyperlink``: pictures and shapes (#847)."""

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

    sheet = sheet_of(session, params.sheet)
    check_sheet(sheet, "objects")
    obj = _drawing(sheet, params.object_id)
    if obj.kind != "image":
        raise CommandError(
            ERROR_INVALID_PARAMS,
            f"Object {params.object_id} is not a picture",
            detail={"object_id": params.object_id, "kind": obj.kind},
        )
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
    values = {"image_data": data, "image_mime": mime, **_fitted_frame(sheet, obj, data)}
    _record(session, sheet, obj.id, "更改图片", values)
    return {"sheet": sheet.name, "object_id": obj.id, "mime": mime}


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
            name="ledger.object.set_hyperlink",
            label="超链接",
            run=set_object_hyperlink,
            params_model=ObjectHyperlinkParams,
            kind=SPREADSHEET,
            summary="为图片、形状、图表或组合添加或删除超链接",
        ),
    ]
