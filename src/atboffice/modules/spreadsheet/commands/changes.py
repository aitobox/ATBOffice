# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``ledger.changes.*``: track, list, accept and reject changes (#905)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from atboffice.control.commands import ERROR_INVALID_PARAMS, CommandError, CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.core.i18n import safe_tr
from atboffice.modules.spreadsheet.calc.references import cell_name
from atboffice.modules.spreadsheet.commands._common import (
    ledger,
    parse_rect,
    plain,
    recalc,
    scope_of,
    sheet_of,
)
from atboffice.modules.spreadsheet.commands.protection import check_sheet
from atboffice.modules.spreadsheet.commands.session import SPREADSHEET
from atboffice.modules.spreadsheet.models import tracked_changes as tracked

#: Changes one ``ledger.changes.list`` gives back.
MAX_LISTED = 1000


@dataclass
class TrackChangesParams:
    """Begin or stop tracking changes to the cells of every sheet.

    Attributes:
        on: True begins from the contents the cells have now; False forgets the changes.
    """

    on: bool = True


@dataclass
class ChangesParams:
    """Name the changes meant.

    Attributes:
        range: Only the changes in these cells, e.g. ``A1:C9``; all when omitted.
        sheet: Sheet name; every sheet when omitted, or the active one with a range.
    """

    range: str | None = None
    sheet: str | None = None


def track(session: DocumentSession, params: TrackChangesParams) -> dict[str, Any]:
    """Body of ``ledger.changes.track``."""
    workbook = ledger(session).workbook
    if params.on != tracked.is_tracking(workbook):
        for sheet in workbook.sheets:
            sheet.change_base = tracked.snapshot(sheet) if params.on else None
    return {"tracking": params.on}


def _chosen(
    session: DocumentSession, params: ChangesParams
) -> list[tuple[Any, list[tracked.Change]]]:
    workbook = ledger(session).workbook
    if not tracked.is_tracking(workbook):
        raise CommandError(ERROR_INVALID_PARAMS, safe_tr("尚未开始跟踪修订。"))
    inside: Callable[[int, int], bool] = lambda _r, _c: True  # noqa: E731
    if params.range:
        r1, c1, r2, c2 = parse_rect(params.range)
        inside = lambda r, c: r1 <= r <= r2 and c1 <= c <= c2  # noqa: E731
    if params.sheet or params.range:
        sheets = [sheet_of(session, params.sheet)]
    else:
        sheets = list(workbook.sheets)
    return [(sheet, list(tracked.changes(sheet, inside))) for sheet in sheets]


def _shown(content: tracked.Content) -> Any:
    if content[1]:
        return "=" + content[1].removeprefix("=")
    return plain(content[0])


def list_changes(session: DocumentSession, params: ChangesParams) -> dict[str, Any]:
    """Body of ``ledger.changes.list``."""
    found = [
        {"sheet": sheet.name, "cell": cell_name(r, c), "old": _shown(old), "new": _shown(new)}
        for sheet, items in _chosen(session, params)
        for r, c, old, new in items
    ]
    return {"count": len(found), "changes": found[:MAX_LISTED]}


def accept(session: DocumentSession, params: ChangesParams) -> dict[str, Any]:
    """Body of ``ledger.changes.accept``."""
    chosen = [(sheet, items) for sheet, items in _chosen(session, params) if items]
    before = [(sheet, dict(sheet.change_base)) for sheet, _items in chosen]
    for sheet, items in chosen:
        for r, c, _old, new in items:
            sheet.change_base[r, c] = new
    after = [(sheet, dict(sheet.change_base)) for sheet, _items in chosen]

    def put(state: list[tuple[Any, dict[Any, Any]]]) -> None:
        for sheet, base in state:
            if sheet.change_base is not None:  # tracking may have been stopped since
                sheet.change_base = dict(base)

    if chosen:
        ledger(session).record_change(
            "changes", lambda: put(before), lambda: put(after), label=safe_tr("接受修订")
        )
    return {"accepted": sum(len(items) for _sheet, items in chosen)}


def reject(session: DocumentSession, params: ChangesParams) -> dict[str, Any]:
    """Body of ``ledger.changes.reject``; one undo step for each sheet."""
    led = ledger(session)
    chosen = [(sheet, items) for sheet, items in _chosen(session, params) if items]
    for sheet, items in chosen:
        # Not ``contents``: refreshing a PivotTable is tracked, and undone, like any change.
        check_sheet(sheet, None, rects=[(r, c, r, c) for r, c, _old, _new in items])
    for sheet, items in chosen:
        rows, cols = [i[0] for i in items], [i[1] for i in items]
        rect = (min(rows), min(cols), max(rows), max(cols))
        with led.undoable_edit(
            "edit", sheet=sheet, scope=scope_of(rect), label=safe_tr("拒绝修订")
        ) as target:
            for r, c, (value, formula, runs), _new in items:
                target.set_cell_value(r, c, value)
                cell = target.cells[r, c]
                cell.formula, cell.cached_value = formula, None
                cell.rich_runs = [run.clone() for run in runs] if runs else None
            recalc(led, target, [(r, c) for r, c, _old, _new in items])
    return {"rejected": sum(len(items) for _sheet, items in chosen)}


def commands() -> list[CommandSpec]:
    """The ``ledger.changes.*`` commands."""
    return [
        CommandSpec(
            name="ledger.changes.track",
            label="修订",
            run=track,
            params_model=TrackChangesParams,
            kind=SPREADSHEET,
            summary="开始或停止跟踪单元格的修订（不保存到文件中）",
            read_only=True,  # the workbook itself does not change
        ),
        CommandSpec(
            name="ledger.changes.list",
            label="列出修订",
            run=list_changes,
            params_model=ChangesParams,
            kind=SPREADSHEET,
            summary="列出开始跟踪以来更改的单元格及其原内容",
            read_only=True,
        ),
        CommandSpec(
            name="ledger.changes.accept",
            label="接受修订",
            run=accept,
            params_model=ChangesParams,
            kind=SPREADSHEET,
            summary="接受修订，单元格保留新内容",
        ),
        CommandSpec(
            name="ledger.changes.reject",
            label="拒绝修订",
            run=reject,
            params_model=ChangesParams,
            kind=SPREADSHEET,
            summary="拒绝修订，单元格恢复原内容",
        ),
    ]
