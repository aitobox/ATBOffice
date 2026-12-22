# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``ledger.view.*``: View > Custom Views (#768).

A custom view records each sheet's zoom, first visible cell, selection and
frozen panes, and the active sheet. Showing it puts those back. A window keeps
the sheet's saved view state current before it adds a view, and shows the
result by re-reading it.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Any

from atboffice.control.commands import ERROR_INVALID_PARAMS, CommandError, CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.core.i18n import safe_tr
from atboffice.modules.spreadsheet.commands._common import ledger
from atboffice.modules.spreadsheet.commands.session import SPREADSHEET
from atboffice.modules.spreadsheet.models import custom_views as cv


@dataclass
class CustomViewParams:
    """A custom view, by name.

    Attributes:
        name: The view's name (any case).
    """

    name: str


def _require_no_tables(workbook: Any) -> None:
    if cv.blocked_by_tables(workbook):
        raise CommandError(
            ERROR_INVALID_PARAMS,
            safe_tr("无法在包含表格的工作簿中使用自定义视图。"),
            detail={"reason": "tables"},
        )


def _record(session: DocumentSession, before: list[cv.CustomView], label: str) -> None:
    led = ledger(session)
    workbook = led.workbook
    after = copy.deepcopy(cv.custom_views(workbook))
    led.record_change(
        "custom_views",
        lambda: cv.set_custom_views(workbook, copy.deepcopy(before)),
        lambda: cv.set_custom_views(workbook, copy.deepcopy(after)),
        label=safe_tr(label),
    )


def add_view(session: DocumentSession, params: CustomViewParams) -> dict[str, Any]:
    """Body of ``ledger.view.add_custom``: save the current views under ``name``."""
    led = ledger(session)
    workbook = led.workbook
    _require_no_tables(workbook)
    name = (params.name or "").strip()
    if not name:
        raise CommandError(ERROR_INVALID_PARAMS, safe_tr("请输入视图名称。"), detail={"name": ""})
    before = copy.deepcopy(cv.custom_views(workbook))
    old = cv.find_view(workbook, name)
    view = cv.CustomView(name=name, active_sheet=workbook.active_sheet.name)
    if old is not None:
        view.guid = old.guid
    for sheet in workbook.sheets:
        view.sheets[sheet.name] = cv.sheet_view_from_state(sheet)
    views = [v for v in cv.custom_views(workbook) if v is not old] + [view]
    cv.set_custom_views(workbook, views)
    _record(session, before, "添加视图")
    return {"name": name, "views": [v.name for v in cv.custom_views(workbook)]}


def delete_view(session: DocumentSession, params: CustomViewParams) -> dict[str, Any]:
    """Body of ``ledger.view.delete_custom``."""
    led = ledger(session)
    workbook = led.workbook
    view = cv.find_view(workbook, params.name)
    if view is None:
        raise CommandError(
            ERROR_INVALID_PARAMS,
            f"No custom view named {params.name!r}",
            detail={"name": params.name, "views": [v.name for v in cv.custom_views(workbook)]},
        )
    before = copy.deepcopy(cv.custom_views(workbook))
    cv.set_custom_views(workbook, [v for v in cv.custom_views(workbook) if v is not view])
    _record(session, before, "删除视图")
    return {"name": view.name, "views": [v.name for v in cv.custom_views(workbook)]}


def show_view(session: DocumentSession, params: CustomViewParams) -> dict[str, Any]:
    """Body of ``ledger.view.show_custom``: put back each sheet's saved view."""
    led = ledger(session)
    workbook = led.workbook
    _require_no_tables(workbook)
    view = cv.find_view(workbook, params.name)
    if view is None:
        raise CommandError(
            ERROR_INVALID_PARAMS,
            f"No custom view named {params.name!r}",
            detail={"name": params.name, "views": [v.name for v in cv.custom_views(workbook)]},
        )
    for sheet in workbook.sheets:
        sv = view.sheets.get(sheet.name)
        if sv is None:
            continue
        vs = sheet.view_state
        vs.zoom_scale = None if sv.zoom == 100 else sv.zoom
        if sv.zoom == 100:
            sheet.extra.pop("zoom", None)
        else:
            sheet.extra["zoom"] = sv.zoom
        vs.top_left_cell = sv.top_left
        vs.pane_top_left_cell = None
        if sv.active_cell:
            vs.active_cell = sv.active_cell
            vs.sqref = sv.sqref or sv.active_cell
        sheet.freeze_rows = sv.freeze_rows
        sheet.freeze_cols = sv.freeze_cols
    names = [sh.name for sh in workbook.sheets]
    if view.active_sheet in names:
        workbook.set_active_sheet_index(names.index(view.active_sheet))
    return {"name": view.name, "active_sheet": view.active_sheet}


def commands() -> list[CommandSpec]:
    """The custom view commands."""

    def spec(name: str, label: str, run: Any, summary: str, **kw: Any) -> CommandSpec:
        return CommandSpec(
            name=name,
            label=label,
            run=run,
            params_model=CustomViewParams,
            kind=SPREADSHEET,
            summary=summary,
            **kw,
        )

    return [
        spec("ledger.view.add_custom", "添加视图", add_view, "将当前显示设置保存为自定义视图"),
        spec("ledger.view.delete_custom", "删除视图", delete_view, "删除自定义视图"),
        # Like Excel, showing a view changes only how the workbook looks: no undo step.
        spec("ledger.view.show_custom", "显示视图", show_view, "显示自定义视图", undoable=False),
    ]
