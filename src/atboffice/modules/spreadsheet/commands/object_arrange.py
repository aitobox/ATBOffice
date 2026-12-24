# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``ledger.object.set_visible``, ``.rename`` and ``.reorder``: the Selection pane's edits.

They work on every object of a sheet, charts included. ``quire.object.*`` has commands of
the same names; in Lectern these are ``lectern.shape.format`` and ``.set_z_order``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from atboffice.control.commands import ERROR_INVALID_PARAMS, CommandError, CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.drawing.stacking import restack
from atboffice.modules.spreadsheet.commands._common import sheet_of
from atboffice.modules.spreadsheet.commands.drawings import _drawing, record_all
from atboffice.modules.spreadsheet.commands.protection import check_sheet
from atboffice.modules.spreadsheet.commands.session import SPREADSHEET


def _invalid(message: str, **detail: Any) -> CommandError:
    return CommandError(ERROR_INVALID_PARAMS, message, detail=detail)


def _objects(sheet: Any, object_ids: list[int]) -> list[Any]:
    if not object_ids:
        raise _invalid("say which objects")
    check_sheet(sheet, "objects")
    return [_drawing(sheet, object_id) for object_id in dict.fromkeys(object_ids)]


@dataclass
class ShowObjectsParams:
    """Show or hide objects. A hidden object stays in the file.

    Attributes:
        object_ids: The objects' ids on their sheet.
        visible: False hides them.
        sheet: Sheet name; the active sheet when omitted.
    """

    object_ids: list[int]
    visible: bool = True
    sheet: str | None = None


def show_objects(session: DocumentSession, params: ShowObjectsParams) -> dict[str, Any]:
    """Body of ``ledger.object.set_visible``."""
    sheet = sheet_of(session, params.sheet)
    objs = _objects(sheet, params.object_ids)
    values = {o.id: {"hidden": not params.visible} for o in objs}
    record_all(session, sheet, "选择和可见性", values)
    return {"sheet": sheet.name, "object_ids": list(values), "visible": params.visible}


@dataclass
class RenameObjectParams:
    """Give an object the name shown in the Selection pane.

    Attributes:
        object_id: The object's id on its sheet.
        name: The new name.
        sheet: Sheet name; the active sheet when omitted.
    """

    object_id: int
    name: str
    sheet: str | None = None


def rename_object(session: DocumentSession, params: RenameObjectParams) -> dict[str, Any]:
    """Body of ``ledger.object.rename``."""
    sheet = sheet_of(session, params.sheet)
    (obj,) = _objects(sheet, [params.object_id])
    name = params.name.strip()
    if not name:
        raise _invalid("the name is empty")
    if obj.kind == "slicer":
        raise _invalid("a slicer keeps the name its filter is known by", object_id=obj.id)
    record_all(session, sheet, "重命名", {obj.id: {"name": name}})
    return {"sheet": sheet.name, "object_id": obj.id, "name": name}


@dataclass
class ReorderObjectsParams:
    """Stack objects in front of or behind others.

    ``front`` and ``back`` pass every other object, ``forward`` and ``backward`` only the
    next one.

    Attributes:
        object_ids: The objects' ids on their sheet.
        where: The way to move them.
        sheet: Sheet name; the active sheet when omitted.
    """

    object_ids: list[int]
    where: Literal["front", "back", "forward", "backward"]
    sheet: str | None = None


def reorder_objects(session: DocumentSession, params: ReorderObjectsParams) -> dict[str, Any]:
    """Body of ``ledger.object.reorder``."""
    sheet = sheet_of(session, params.sheet)
    chosen = {id(o) for o in _objects(sheet, params.object_ids)}
    order = sorted(sheet.drawings, key=lambda o: o.z_index)
    new = restack(order, chosen, params.where)
    if any(a is not b for a, b in zip(order, new, strict=True)):
        values = {o.id: {"z_index": z} for z, o in enumerate(new)}
        record_all(session, sheet, "叠放次序", values)
    return {"sheet": sheet.name, "order": [o.id for o in new]}


def commands() -> list[CommandSpec]:
    return [
        CommandSpec(
            name="ledger.object.set_visible",
            label="选择和可见性",
            run=show_objects,
            params_model=ShowObjectsParams,
            kind=SPREADSHEET,
            summary="显示或隐藏工作表中的对象",
        ),
        CommandSpec(
            name="ledger.object.rename",
            label="重命名",
            run=rename_object,
            params_model=RenameObjectParams,
            kind=SPREADSHEET,
            summary="更改对象在选择窗格中的名称",
        ),
        CommandSpec(
            name="ledger.object.reorder",
            label="叠放次序",
            run=reorder_objects,
            params_model=ReorderObjectsParams,
            kind=SPREADSHEET,
            summary="将对象上移、下移、置于顶层或置于底层",
        ),
    ]
