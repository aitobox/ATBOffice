# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Sheet and workbook protection: the one guard every Ledger edit goes through (#690).

The rules are the ones ``GridViewport.guard_protect`` has always applied in
the window, moved here so a command from an agent is refused exactly when the
same edit from a person would be:

* a sheet with the legacy ``protected`` flag refuses everything;
* a sheet whose ``protection`` is enabled refuses an edit unless the
  permission it needs (``formatCells``, ``insertRows``...) was left allowed,
  or, for a cell edit, every target cell is unlocked;
* a workbook whose structure is locked refuses adding, deleting, renaming,
  moving or recolouring sheets;
* the contents of a PivotTable's cells are its own: they change when it is
  refreshed, and an edit of them is refused on any sheet (#1190).

The ``ledger.protect.*`` commands set and clear protection with the same
payload the Protect Sheet / Protect Workbook dialogs build.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any

from atboffice.control.commands import (
    ERROR_INVALID_PARAMS,
    CommandError,
    CommandSpec,
    ProtectedError,
)
from atboffice.control.session import DocumentSession
from atboffice.core.i18n import safe_tr
from atboffice.modules.spreadsheet.commands._common import (
    CHARTSHEET_MESSAGE,
    Rect,
    ledger,
    sheet_of,
)
from atboffice.modules.spreadsheet.commands.session import SPREADSHEET
from atboffice.modules.spreadsheet.models.edit_ranges import is_open
from atboffice.modules.spreadsheet.models.sheet_model import SHEET_PROTECTION_DEFAULTS
from atboffice.modules.spreadsheet.protection_hash import hash_password, verify_password

#: Protect Sheet dialog permission ids and the worksheet XML attribute each maps to.
PERMISSION_ATTRS: dict[str, str] = {
    "select_locked_cells": "selectLockedCells",
    "select_unlocked_cells": "selectUnlockedCells",
    "format_cells": "formatCells",
    "format_columns": "formatColumns",
    "format_rows": "formatRows",
    "insert_columns": "insertColumns",
    "insert_rows": "insertRows",
    "insert_hyperlinks": "insertHyperlinks",
    "delete_columns": "deleteColumns",
    "delete_rows": "deleteRows",
    "sort": "sort",
    "use_autofilter": "autoFilter",
    "use_pivot_reports": "pivotTables",
    "edit_objects": "objects",
    "edit_scenarios": "scenarios",
}

#: Permissions a newly protected sheet allows, as in Excel.
DEFAULT_PERMISSIONS: dict[str, bool] = {
    perm: perm in ("select_locked_cells", "select_unlocked_cells") for perm in PERMISSION_ATTRS
}

#: Title of the message shown when protection refuses an edit.
PROTECTED_TITLE = "工作表受保护"

#: Shown when a sheet with the legacy ``protected`` flag refuses an edit.
SHEET_PROTECTED_MESSAGE = (
    "您试图更改的单元格位于受保护的工作表中。\n若要修改受保护的单元格，请先撤消工作表保护。"
)

#: Shown when protection refuses an edit of locked cells or a disallowed action.
CELLS_PROTECTED_MESSAGE = (
    "您试图更改的单元格或图表受保护，因而是只读的。\n\n"
    "若要修改受保护的单元格或图表，请先使用“撤消工作表保护”命令（在“工具”菜单的“保护”子菜单中）。"
)

#: The same, naming where the command is when the window shows the Ribbon.
CELLS_PROTECTED_RIBBON_MESSAGE = (
    "您试图更改的单元格或图表受保护，因而是只读的。\n\n"
    "若要修改受保护的单元格或图表，请先使用“审阅 > 撤消工作表保护”命令。"
)

#: Shown when a locked workbook structure refuses a sheet edit.
WORKBOOK_PROTECTED_MESSAGE = "工作簿有保护，不能更改。"

#: Shown when an edit would change cells of a PivotTable.
PIVOT_TABLE_MESSAGE = "不能更改数据透视表的这一部分。"

#: Cells looked at per range when deciding whether a cell edit touches a locked cell.
_SCAN_ROWS, _SCAN_COLS = 500, 100


def protection_error(
    sheet: Any,
    permission: str | None = None,
    rects: list[Rect] | None = None,
    *,
    contents: bool = False,
) -> ProtectedError | None:
    """Why protection refuses an edit of ``sheet``, or None when it allows it.

    ``permission`` is the worksheet attribute the edit needs (``"formatCells"``,
    ``"insertRows"``...). ``rects`` are the cells a cell edit changes; the edit
    is allowed when none of them is locked. A cell that does not exist yet is
    locked, as in Excel. A chart sheet has no cells, so it refuses every edit of cells.
    ``contents`` says the edit changes what ``rects`` hold, not just how they look or
    what is attached to them; it is then refused inside a PivotTable too.
    """
    error = _sheet_protection_error(sheet, permission, rects)
    if error is None and contents and rects:
        error = pivot_table_error(sheet, rects)
    return error


def pivot_table_error(sheet: Any, rects: list[Rect]) -> ProtectedError | None:
    """The refusal of an edit that changes cells of a PivotTable of ``sheet``, else None."""
    tables = pivot_table_rects(sheet)
    if not any(_overlap(rect, table) for rect in rects for table in tables):
        return None
    return ProtectedError(
        safe_tr(PIVOT_TABLE_MESSAGE),
        detail={"sheet": getattr(sheet, "name", ""), "reason": "pivot_table"},
    )


def pivot_table_rects(sheet: Any) -> list[Rect]:
    """The cells of each PivotTable on ``sheet``: Ledger's own and those read from a file."""
    rects = [report.bbox for report in getattr(sheet, "pivot_reports", None) or ()]
    rects += [(v.r1, v.c1, v.r2, v.c2) for v in getattr(sheet, "pivot_views", None) or ()]
    return rects


def _overlap(a: Rect, b: Rect) -> bool:
    return a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]


def _sheet_protection_error(
    sheet: Any, permission: str | None, rects: list[Rect] | None
) -> ProtectedError | None:
    name = getattr(sheet, "name", "")
    if getattr(sheet, "is_chartsheet", False) and (rects or permission not in (None, "objects")):
        return ProtectedError(
            safe_tr(CHARTSHEET_MESSAGE), detail={"sheet": name, "reason": "chartsheet"}
        )
    if getattr(sheet, "protected", False):
        return ProtectedError(
            safe_tr(SHEET_PROTECTED_MESSAGE), detail={"sheet": name, "reason": "sheet"}
        )
    protection = getattr(sheet, "protection", None)
    if not protection or not protection.get("enabled", False):
        return None
    attrs = protection.get("attrs") or {}
    if permission and attrs.get(permission, SHEET_PROTECTION_DEFAULTS.get(permission)) in (
        "0",
        "false",
    ):
        return None
    if rects:
        if not any(_has_locked_cell(sheet, rect) for rect in rects):
            return None
    detail: dict[str, Any] = {"sheet": name, "reason": "locked"}
    if permission:
        detail["permission"] = permission
    return ProtectedError(safe_tr(CELLS_PROTECTED_MESSAGE), detail=detail)


def refusal_text(error: Any, *, ribbon: bool = False) -> str:
    """What to tell the person about a refused edit, in the words of the menus they see.

    ``error`` is a :class:`ProtectedError` or the error of a command result.
    """
    if ribbon and (error.detail or {}).get("reason") == "locked":
        return safe_tr(CELLS_PROTECTED_RIBBON_MESSAGE)
    return str(error.message)


def permission_allowed(sheet: Any, permission: str | None) -> bool:
    """Whether everyone may do ``permission`` on ``sheet``; None is never allowed when protected."""
    return protection_error(sheet, permission) is None


def _has_locked_cell(sheet: Any, rect: Rect) -> bool:
    r1, c1, r2, c2 = rect
    for r in range(r1, min(r2 + 1, r1 + _SCAN_ROWS)):
        for c in range(c1, min(c2 + 1, c1 + _SCAN_COLS)):
            cell = sheet.get_cell(r, c) or sheet.style_template(r, c)
            if (cell is None or getattr(cell, "locked", True)) and not is_open(sheet, r, c):
                return True
    return False


def check_sheet(
    sheet: Any,
    permission: str | None = None,
    rects: list[Rect] | None = None,
    *,
    contents: bool = False,
) -> None:
    """Raise :class:`ProtectedError` when protection refuses the edit.

    See :func:`protection_error` for the arguments.
    """
    error = protection_error(sheet, permission, rects, contents=contents)
    if error is not None:
        raise error


def workbook_is_protected(workbook: Any) -> bool:
    """True when the workbook structure or windows are locked."""
    attrs = getattr(workbook, "extra", {}).get("protection") if workbook is not None else None
    if not isinstance(attrs, dict):
        return False
    return any(attrs.get(k) in ("1", "true") for k in ("lockStructure", "lockWindows"))


def structure_locked(workbook: Any) -> bool:
    """True when the workbook refuses adding, deleting, renaming or moving sheets."""
    attrs = getattr(workbook, "extra", {}).get("protection") if workbook is not None else None
    return isinstance(attrs, dict) and attrs.get("lockStructure") in ("1", "true")


def check_workbook_structure(workbook: Any) -> None:
    """Raise :class:`ProtectedError` when the workbook structure is locked."""
    if structure_locked(workbook):
        raise ProtectedError(
            safe_tr(WORKBOOK_PROTECTED_MESSAGE), detail={"reason": "workbook_structure"}
        )


def sheet_protection_payload(
    permissions: dict[str, bool] | None = None,
    password: str = "",
    *,
    protect_contents: bool = True,
) -> dict[str, Any]:
    """The ``SheetDataModel.protection`` dict the Protect Sheet dialog builds.

    ``permissions`` maps :data:`PERMISSION_ATTRS` ids to whether everyone may
    still do that; missing ids take :data:`DEFAULT_PERMISSIONS`.
    """
    perms = dict(DEFAULT_PERMISSIONS)
    perms.update({k: bool(v) for k, v in (permissions or {}).items() if k in PERMISSION_ATTRS})
    attrs: dict[str, str] = {"sheet": "1" if protect_contents else "0"}
    for perm_id, allowed in perms.items():
        attrs[PERMISSION_ATTRS[perm_id]] = "0" if allowed else "1"
    if password:
        attrs.update(hash_password(password))
    return {
        "enabled": protect_contents,
        "locked": protect_contents,
        "sheet": "1" if protect_contents else "0",
        "has_password": bool(password),
        "permissions": perms,
        "attrs": attrs,
    }


def workbook_protection_payload(
    *, structure: bool = True, windows: bool = False, password: str = ""
) -> dict[str, Any]:
    """The ``WorkbookModel.protection`` dict the Protect Workbook dialog builds."""
    return {
        "structure": structure,
        "windows": windows,
        "has_password": bool(password),
        "password_attrs": hash_password(password, prefix="workbook") if password else {},
    }


def workbook_protection_attrs(payload: dict[str, Any]) -> dict[str, str]:
    """The ``workbook.extra["protection"]`` attributes a protection payload stands for."""
    attrs: dict[str, str] = {}
    if payload.get("structure"):
        attrs["lockStructure"] = "1"
    if payload.get("windows"):
        attrs["lockWindows"] = "1"
    if attrs:
        attrs.update(payload.get("password_attrs") or {})
    return attrs


def sheet_password_matches(sheet: Any, password: str) -> bool:
    """Whether ``password`` unprotects ``sheet`` (any password when it has none)."""
    prot = getattr(sheet, "protection", None)
    if not prot:
        return True
    attrs = prot.get("attrs") if isinstance(prot.get("attrs"), dict) else prot
    return verify_password(attrs, password)


def workbook_password_matches(workbook: Any, password: str) -> bool:
    """Whether ``password`` unprotects ``workbook`` (any password when it has none)."""
    attrs = workbook.extra.get("protection")
    return verify_password(attrs, password, prefix="workbook")


# -- commands ---------------------------------------------------------------------------


@dataclass
class ProtectSheetParams:
    """Protect a sheet.

    Attributes:
        sheet: Sheet name; the active sheet when omitted.
        password: Password needed to unprotect it; none when empty.
        permissions: Protect Sheet permission ids (``format_cells``,
            ``insert_rows``, ``sort``, ``use_autofilter``...) mapped to whether
            everyone may still do that.
        protect_contents: Protect the locked cells' contents too (the Protect
            Sheet dialog's first box). Off leaves the sheet editable and only
            records the permissions.
    """

    sheet: str | None = None
    password: str = ""
    permissions: dict[str, bool] = field(default_factory=dict)
    protect_contents: bool = True


@dataclass
class UnprotectSheetParams:
    """Unprotect a sheet.

    Attributes:
        sheet: Sheet name; the active sheet when omitted.
        password: The sheet's password, if it has one.
    """

    sheet: str | None = None
    password: str = ""


@dataclass
class ProtectWorkbookParams:
    """Protect the workbook.

    Attributes:
        structure: Lock adding, deleting, renaming and moving sheets.
        windows: Lock the workbook windows.
        password: Password needed to unprotect it; none when empty.
    """

    structure: bool = True
    windows: bool = False
    password: str = ""


@dataclass
class UnprotectWorkbookParams:
    """Unprotect the workbook.

    Attributes:
        password: The workbook's password, if it has one.
    """

    password: str = ""


def _set_sheet_protection(
    session: DocumentSession, sheet_name: str | None, value: Any, action: str, label: str
) -> None:
    led = ledger(session)
    sheet = sheet_of(session, sheet_name)
    before = copy.deepcopy(sheet.protection)
    after = copy.deepcopy(value)

    def put(state: Any) -> None:
        sheet.protection = copy.deepcopy(state)
        sheet.dirty = True

    put(after)
    led.record_change(action, lambda: put(before), lambda: put(after), label=safe_tr(label))


def protect_sheet(session: DocumentSession, params: ProtectSheetParams) -> dict[str, Any]:
    """Body of ``ledger.protect.sheet``."""
    unknown = sorted(set(params.permissions) - set(PERMISSION_ATTRS))
    if unknown:
        raise CommandError(
            ERROR_INVALID_PARAMS,
            f"Unknown permissions: {', '.join(unknown)}",
            detail={"unknown": unknown, "known": sorted(PERMISSION_ATTRS)},
        )
    current = sheet_of(session, params.sheet)
    if (current.protection or {}).get("enabled") or getattr(current, "protected", False):
        raise ProtectedError(
            safe_tr("工作表已受保护。请先撤消工作表保护。"),
            detail={"sheet": current.name, "reason": "already_protected"},
        )
    payload = sheet_protection_payload(
        params.permissions, params.password, protect_contents=params.protect_contents
    )
    _set_sheet_protection(session, params.sheet, payload, "protect_sheet", "保护工作表")
    sheet = sheet_of(session, params.sheet)
    return {"sheet": sheet.name, "protected": True, "has_password": bool(params.password)}


def unprotect_sheet(session: DocumentSession, params: UnprotectSheetParams) -> dict[str, Any]:
    """Body of ``ledger.protect.unprotect_sheet``."""
    sheet = sheet_of(session, params.sheet)
    if not sheet_password_matches(sheet, params.password):
        raise ProtectedError(safe_tr("密码不正确。"), detail={"sheet": sheet.name})
    _set_sheet_protection(session, params.sheet, None, "unprotect_sheet", "撤消工作表保护")
    return {"sheet": sheet.name, "protected": False}


def protect_workbook(session: DocumentSession, params: ProtectWorkbookParams) -> dict[str, Any]:
    """Body of ``ledger.protect.workbook``."""
    led = ledger(session)
    workbook = led.workbook
    if workbook_is_protected(workbook):
        raise ProtectedError(
            safe_tr("工作簿已受保护。请先撤消工作簿保护。"),
            detail={"reason": "already_protected"},
        )
    payload = workbook_protection_payload(
        structure=params.structure, windows=params.windows, password=params.password
    )
    set_workbook_protection(led, payload, "protect_workbook", "保护工作簿")
    return {
        "structure": params.structure,
        "windows": params.windows,
        "protected": workbook_is_protected(workbook),
    }


def unprotect_workbook(session: DocumentSession, params: UnprotectWorkbookParams) -> dict[str, Any]:
    """Body of ``ledger.protect.unprotect_workbook``."""
    led = ledger(session)
    if workbook_is_protected(led.workbook) and not workbook_password_matches(
        led.workbook, params.password
    ):
        raise ProtectedError(safe_tr("密码不正确。"), detail={"reason": "password"})
    set_workbook_protection(led, None, "unprotect_workbook", "撤消工作簿保护")
    return {"protected": False}


def set_workbook_protection(
    session: Any, payload: dict[str, Any] | None, action: str, label: str
) -> None:
    """Set (``payload``) or clear (None) workbook protection as one undo step."""
    workbook = session.workbook
    before = (
        copy.deepcopy(getattr(workbook, "protection", None)),
        copy.deepcopy(workbook.extra.get("protection")),
    )
    attrs = workbook_protection_attrs(payload) if payload else {}
    after = (copy.deepcopy(payload), attrs or None)

    def put(state: tuple[Any, Any]) -> None:
        workbook.protection = copy.deepcopy(state[0])
        if state[1]:
            workbook.extra["protection"] = copy.deepcopy(state[1])
        else:
            workbook.extra.pop("protection", None)
        workbook.dirty = True

    put(after)
    session.record_change(
        action, lambda: put(before), lambda: put(after), label=safe_tr(label), scope="protect"
    )


@dataclass
class WriteAccessParams:
    """Give the workbook's password to modify.

    Attributes:
        password: The password to modify the workbook was saved with.
    """

    password: str = ""


def write_access(session: DocumentSession, params: WriteAccessParams) -> dict[str, Any]:
    """Body of ``ledger.protect.write_access``: leave read-only with the right password (#782).

    The workbook's ``<fileSharing>`` stays as it was, so a save keeps asking
    for the password next time, as in Excel.
    """
    from atboffice.modules.spreadsheet.models.file_sharing import (
        has_write_password,
        reserved_by,
        verify_write_password,
    )

    led = ledger(session)
    workbook = led.workbook
    if not has_write_password(workbook):
        return {"read_only": bool(session.read_only), "write_reserved": False}
    if not verify_write_password(workbook, params.password):
        raise ProtectedError(
            safe_tr("密码不正确。"),
            detail={"reason": "password", "reserved_by": reserved_by(workbook)},
        )
    session.read_only = False
    window = session.window
    if window is not None and hasattr(window, "set_write_reserved_read_only"):
        window.set_write_reserved_read_only(False)
    return {"read_only": False, "write_reserved": True}


def commands() -> list[CommandSpec]:
    """The ``ledger.protect.*`` commands."""
    return [
        CommandSpec(
            name="ledger.protect.sheet",
            label="保护工作表",
            run=protect_sheet,
            params_model=ProtectSheetParams,
            kind=SPREADSHEET,
            summary="保护工作表，可设置密码和允许的操作",
        ),
        CommandSpec(
            name="ledger.protect.unprotect_sheet",
            label="撤消工作表保护",
            run=unprotect_sheet,
            params_model=UnprotectSheetParams,
            kind=SPREADSHEET,
            summary="撤消工作表保护（需要密码时提供密码）",
        ),
        CommandSpec(
            name="ledger.protect.workbook",
            label="保护工作簿",
            run=protect_workbook,
            params_model=ProtectWorkbookParams,
            kind=SPREADSHEET,
            summary="锁定工作簿结构或窗口",
        ),
        CommandSpec(
            name="ledger.protect.unprotect_workbook",
            label="撤消工作簿保护",
            run=unprotect_workbook,
            params_model=UnprotectWorkbookParams,
            kind=SPREADSHEET,
            summary="撤消工作簿保护（需要密码时提供密码）",
        ),
        CommandSpec(
            name="ledger.protect.write_access",
            label="输入修改权限密码",
            run=write_access,
            params_model=WriteAccessParams,
            kind=SPREADSHEET,
            summary="提供修改权限密码，使以只读方式打开的工作簿可以保存",
            # The workbook itself does not change, so this is not an edit to undo or save.
            read_only=True,
        ),
    ]
