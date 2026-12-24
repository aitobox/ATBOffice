# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``ledger.link.*`` and ``ledger.data.connections``: other workbooks and data sources (#905)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from atboffice.control.commands import ERROR_INVALID_PARAMS, CommandError, CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.core.i18n import safe_tr
from atboffice.modules.spreadsheet.commands._common import ledger
from atboffice.modules.spreadsheet.commands.protection import check_sheet
from atboffice.modules.spreadsheet.commands.session import SPREADSHEET
from atboffice.modules.spreadsheet.models import defined_names, workbook_links


@dataclass
class NoParams:
    """No settings."""


@dataclass
class LinkParams:
    """Name an external link.

    Attributes:
        index: Its number, from 1, as ``ledger.link.list`` gives it.
    """

    index: int


@dataclass
class ChangeSourceParams:
    """Point an external link at another workbook.

    Attributes:
        index: Its number, from 1, as ``ledger.link.list`` gives it.
        target: Path or address of the workbook. The stored values stay until the link is
            updated in a program that opens it.
    """

    index: int
    target: str


def _link(workbook: Any, index: int) -> tuple[list[Any], Any]:
    found = workbook_links.links(workbook)
    if not 1 <= index <= len(found):
        raise CommandError(
            ERROR_INVALID_PARAMS,
            f"index must be 1 to {len(found)}, not {index}",
            detail={"index": index, "links": len(found)},
        )
    return found, found[index - 1]


def _uses(workbook: Any) -> dict[int, int]:
    counts: dict[int, int] = {}
    for sheet in workbook.sheets:
        for cell in sheet.cells.values():
            for n in workbook_links.indexes(cell.formula or ""):
                counts[n] = counts.get(n, 0) + 1
    return counts


def list_links(session: DocumentSession, params: NoParams) -> dict[str, Any]:
    """Body of ``ledger.link.list``."""
    workbook = ledger(session).workbook
    uses = _uses(workbook)
    return {
        "links": [
            {
                "index": n,
                "target": link.target,
                "kind": link.kind,
                "sheets": list(link.sheets),
                "cells": uses.get(n, 0),
            }
            for n, link in enumerate(workbook_links.links(workbook), start=1)
        ]
    }


def _set_links(led: Any, new: list[Any], action: str, label: str) -> None:
    workbook = led.workbook
    before = workbook.extra.get(workbook_links.KEY)

    def put(state: list[Any] | None) -> None:
        if state is None:
            workbook.extra.pop(workbook_links.KEY, None)
        else:
            workbook.extra[workbook_links.KEY] = list(state)

    put(new)
    led.record_change(action, lambda: put(before), lambda: put(new), label=label)


def change_source(session: DocumentSession, params: ChangeSourceParams) -> dict[str, Any]:
    """Body of ``ledger.link.change_source``."""
    led = ledger(session)
    found, link = _link(led.workbook, params.index)
    target = params.target.strip()
    if not target or link.kind != "workbook":
        raise CommandError(
            ERROR_INVALID_PARAMS, safe_tr("无法更改此链接的源。"), detail={"index": params.index}
        )
    found[params.index - 1] = workbook_links.with_target(link, target)
    _set_links(led, found, "change_source", safe_tr("更改源"))
    return {"index": params.index, "target": target}


def break_link(session: DocumentSession, params: LinkParams) -> dict[str, Any]:
    """Body of ``ledger.link.break``: formulas that use the link become their values."""
    led = ledger(session)
    workbook = led.workbook
    found, link = _link(workbook, params.index)
    using = [
        (sheet, cell)
        for sheet in workbook.sheets
        for cell in sheet.cells.values()
        if params.index in workbook_links.indexes(cell.formula or "")
    ]
    for sheet in {id(sheet): sheet for sheet, _cell in using}.values():
        check_sheet(sheet)

    def renumber(n: int) -> int:
        return n - 1 if n > params.index else n

    with led.structure_edit("break_link", label=safe_tr("断开链接")):
        for _sheet, cell in using:
            cell.formula = None
        for sheet in workbook.sheets:
            for cell in sheet.cells.values():
                if cell.formula and workbook_links.indexes(cell.formula):
                    cell.formula = workbook_links.map_indexes(cell.formula, renumber)
                    sheet.dirty = True
        for sheet, _cell in using:
            sheet.dirty = True
        names = defined_names.read(workbook)
        for name in names:
            if params.index in workbook_links.indexes(name.ref):
                name.ref = "#REF!"
            else:
                name.ref = workbook_links.map_indexes(name.ref, renumber)
        if names:
            defined_names.write(workbook, names)
        del found[params.index - 1]
        workbook.extra[workbook_links.KEY] = found
    return {"broken": link.target, "cells": len(using)}


def list_connections(session: DocumentSession, params: NoParams) -> dict[str, Any]:
    """Body of ``ledger.data.connections``."""
    return {"connections": workbook_links.connections(ledger(session).workbook)}


def commands() -> list[CommandSpec]:
    """The link and connection commands."""
    return [
        CommandSpec(
            name="ledger.link.list",
            label="编辑链接",
            run=list_links,
            params_model=NoParams,
            kind=SPREADSHEET,
            summary="列出工作簿引用的其他工作簿",
            read_only=True,
        ),
        CommandSpec(
            name="ledger.link.change_source",
            label="更改源",
            run=change_source,
            params_model=ChangeSourceParams,
            kind=SPREADSHEET,
            summary="把外部链接指向另一个工作簿",
        ),
        CommandSpec(
            name="ledger.link.break",
            label="断开链接",
            run=break_link,
            params_model=LinkParams,
            kind=SPREADSHEET,
            summary="断开外部链接，使用它的公式变为当前值",
        ),
        CommandSpec(
            name="ledger.data.connections",
            label="连接",
            run=list_connections,
            params_model=NoParams,
            kind=SPREADSHEET,
            summary="列出工作簿的数据连接",
            read_only=True,
        ),
    ]
