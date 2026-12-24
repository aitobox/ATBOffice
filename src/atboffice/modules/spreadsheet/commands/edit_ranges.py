# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``ledger.protect.edit_ranges.*``: Allow Users to Edit Ranges (#905)."""

from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Any

from atboffice.control.commands import (
    ERROR_INVALID_PARAMS,
    CommandError,
    CommandSpec,
    ProtectedError,
)
from atboffice.control.session import DocumentSession
from atboffice.core.i18n import safe_tr
from atboffice.modules.spreadsheet.commands._common import ledger, parse_rect, sheet_of
from atboffice.modules.spreadsheet.commands.session import SPREADSHEET
from atboffice.modules.spreadsheet.models.edit_ranges import OPENED, EditRange
from atboffice.modules.spreadsheet.protection_hash import hash_password, verify_password


@dataclass
class SetEditRangeParams:
    """Let people edit a range of the sheet while it is protected.

    Attributes:
        name: Title of the range. A range of that title is replaced.
        range: The cells, e.g. ``B2:C9``; several ranges separated by spaces.
        password: Password that opens the range; empty lets everyone edit it. Left out,
            a replaced range keeps its password.
        sheet: Sheet name; the active sheet when omitted.
    """

    name: str
    range: str
    password: str | None = None
    sheet: str | None = None


@dataclass
class EditRangeNameParams:
    """Name a range that people may edit.

    Attributes:
        name: Title of the range.
        sheet: Sheet name; the active sheet when omitted.
    """

    name: str
    sheet: str | None = None


@dataclass
class OpenEditRangeParams:
    """Give the password of a range, so that it can be edited until the workbook is closed.

    Attributes:
        name: Title of the range.
        password: Its password.
        sheet: Sheet name; the active sheet when omitted.
    """

    name: str
    password: str = ""
    sheet: str | None = None


@dataclass
class ListEditRangesParams:
    """List the ranges people may edit.

    Attributes:
        sheet: Sheet name; the active sheet when omitted.
    """

    sheet: str | None = None


def _find(sheet: Any, name: str) -> EditRange:
    for er in sheet.edit_ranges:
        if er.name.lower() == name.strip().lower():
            return er
    raise CommandError(
        ERROR_INVALID_PARAMS,
        f"No range {name!r} on sheet {sheet.name!r}",
        detail={"name": name, "ranges": [er.name for er in sheet.edit_ranges]},
    )


def _editable(session: DocumentSession, name: str | None) -> Any:
    sheet = sheet_of(session, name)
    if (sheet.protection or {}).get("enabled") or getattr(sheet, "protected", False):
        raise ProtectedError(
            safe_tr("工作表已受保护。请先撤消工作表保护。"),
            detail={"sheet": sheet.name, "reason": "sheet"},
        )
    return sheet


def _put(session: DocumentSession, sheet: Any, ranges: list[EditRange]) -> None:
    before, after = copy.deepcopy(sheet.edit_ranges), copy.deepcopy(ranges)

    def put(state: list[EditRange]) -> None:
        sheet.edit_ranges = copy.deepcopy(state)
        sheet.dirty = True

    put(after)
    ledger(session).record_change(
        "edit_ranges",
        lambda: put(before),
        lambda: put(after),
        label=safe_tr("允许用户编辑区域"),
    )


def set_range(session: DocumentSession, params: SetEditRangeParams) -> dict[str, Any]:
    """Body of ``ledger.protect.edit_ranges.set``."""
    sheet = _editable(session, params.sheet)
    name = params.name.strip()
    if not name:
        raise CommandError(ERROR_INVALID_PARAMS, safe_tr("请输入标题。"), detail={"name": ""})
    rects = [parse_rect(part) for part in params.range.replace("$", "").split()]
    if not rects:
        raise CommandError(
            ERROR_INVALID_PARAMS, "range must name some cells", detail={"range": params.range}
        )
    ranges = copy.deepcopy(sheet.edit_ranges)
    old = next((er for er in ranges if er.name.lower() == name.lower()), None)
    attrs = dict(old.attrs) if old is not None else {}
    if params.password is not None:
        descriptor = attrs.get("securityDescriptor")
        attrs = dict(hash_password(params.password)) if params.password else {}
        if descriptor:
            attrs["securityDescriptor"] = descriptor
    made = EditRange(name, rects, attrs)
    if old is not None:
        ranges[ranges.index(old)] = made
    else:
        ranges.append(made)
    _put(session, sheet, ranges)
    return {"sheet": sheet.name, "name": name, "range": made.sqref}


def delete_range(session: DocumentSession, params: EditRangeNameParams) -> dict[str, Any]:
    """Body of ``ledger.protect.edit_ranges.delete``."""
    sheet = _editable(session, params.sheet)
    gone = _find(sheet, params.name)
    _put(session, sheet, [er for er in sheet.edit_ranges if er is not gone])
    return {"sheet": sheet.name, "deleted": gone.name}


def open_range(session: DocumentSession, params: OpenEditRangeParams) -> dict[str, Any]:
    """Body of ``ledger.protect.edit_ranges.open``."""
    sheet = sheet_of(session, params.sheet)
    er = _find(sheet, params.name)
    if er.has_password and not verify_password(er.attrs, params.password):
        raise ProtectedError(safe_tr("密码不正确。"), detail={"sheet": sheet.name, "name": er.name})
    sheet.extra.setdefault(OPENED, set()).add(er.name)
    return {"sheet": sheet.name, "open": er.name}


def list_ranges(session: DocumentSession, params: ListEditRangesParams) -> dict[str, Any]:
    """Body of ``ledger.protect.edit_ranges.list``."""
    sheet = sheet_of(session, params.sheet)
    return {
        "sheet": sheet.name,
        "ranges": [
            {"name": er.name, "range": er.sqref, "has_password": er.has_password}
            for er in sheet.edit_ranges
        ],
    }


def commands() -> list[CommandSpec]:
    """The ``ledger.protect.edit_ranges.*`` commands."""
    return [
        CommandSpec(
            name="ledger.protect.edit_ranges.set",
            label="允许用户编辑区域",
            run=set_range,
            params_model=SetEditRangeParams,
            kind=SPREADSHEET,
            summary="指定工作表受保护时仍可编辑的区域，可设置密码",
        ),
        CommandSpec(
            name="ledger.protect.edit_ranges.delete",
            label="删除可编辑区域",
            run=delete_range,
            params_model=EditRangeNameParams,
            kind=SPREADSHEET,
            summary="删除工作表受保护时可编辑的区域",
        ),
        CommandSpec(
            name="ledger.protect.edit_ranges.open",
            label="取消锁定区域",
            run=open_range,
            params_model=OpenEditRangeParams,
            kind=SPREADSHEET,
            summary="提供可编辑区域的密码，在关闭工作簿之前可以编辑该区域",
            read_only=True,  # nothing in the workbook changes
        ),
        CommandSpec(
            name="ledger.protect.edit_ranges.list",
            label="列出可编辑区域",
            run=list_ranges,
            params_model=ListEditRangesParams,
            kind=SPREADSHEET,
            summary="列出工作表受保护时可编辑的区域",
            read_only=True,
        ),
    ]
