# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``ledger.comment.*`` and ``ledger.hyperlink.*``: notes and links on cells (#690)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from atboffice.control.commands import ERROR_INVALID_PARAMS, CommandError, CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.modules.spreadsheet.calc.references import cell_name, parse_cell
from atboffice.modules.spreadsheet.commands._common import (
    Rect,
    a1,
    cell_sheet_of,
    ledger,
    parse_point,
    parse_rect,
    require_cells,
    scope_of,
)
from atboffice.modules.spreadsheet.commands.protection import check_sheet
from atboffice.modules.spreadsheet.commands.session import SPREADSHEET

#: Hyperlink text colour when the workbook theme names none.
DEFAULT_HYPERLINK_COLOR = "#0000FF"


def hyperlink_color(workbook: Any) -> str:
    """The theme's hyperlink colour (the Hyperlink cell style)."""
    colors = getattr(workbook, "theme_colors", None) or []
    return str(colors[10]) if len(colors) > 10 else DEFAULT_HYPERLINK_COLOR


def link_position(link: dict[str, Any]) -> tuple[int, int] | None:
    """The (row, column) a link dictionary sits on."""
    if link.get("r") is not None and link.get("c") is not None:
        return int(link["r"]), int(link["c"])
    ref = parse_cell(str(link.get("ref") or "").split(":")[0].replace("$", ""))
    return None if ref is None else (ref["r"], ref["c"])


def _inside(link: Any, rect: Rect) -> bool:
    if not isinstance(link, dict):
        return False
    pos = link_position(link)
    return pos is not None and rect[0] <= pos[0] <= rect[2] and rect[1] <= pos[1] <= rect[3]


def link_cells(sheet: Any, rect: Rect, data: dict[str, Any], color: str) -> int:
    """Link every cell of ``rect`` and give it the Hyperlink style; returns how many.

    ``data`` holds ``target`` / ``location`` / ``tooltip`` and an optional
    ``display`` text, written into empty cells (or into the cell when it is one).
    """
    r1, c1, r2, c2 = rect
    single = (r1, c1) == (r2, c2)
    keep = [lk for lk in getattr(sheet, "links", []) if not _inside(lk, rect)]
    display = data.get("display")
    count = 0
    for r in range(r1, r2 + 1):
        for c in range(c1, c2 + 1):
            cell = sheet.ensure_cell(r, c)
            if display and (single or cell.value in (None, "")):
                cell.value = display
            styled = cell.fg_color in (None, color)
            if styled:
                cell.fg_color = color
                cell.underline = True
            keep.append(
                {
                    "r": r,
                    "c": c,
                    "ref": cell_name(r, c),
                    "target": data.get("target", ""),
                    "location": data.get("location", ""),
                    "display": display or "",
                    "tooltip": data.get("tooltip", ""),
                    "styled": styled,
                }
            )
            count += 1
    sheet.links = keep
    sheet.dirty = True
    return count


def unlink_cells(sheet: Any, rect: Rect, color: str) -> int:
    """Remove the links inside ``rect`` and their Hyperlink style; returns how many.

    The style stays on a cell the person recoloured since.
    """
    links = getattr(sheet, "links", [])
    removed = [lk for lk in links if _inside(lk, rect)]
    sheet.links = [lk for lk in links if not _inside(lk, rect)]
    for lk in removed:
        pos = link_position(lk)
        cell = sheet.get_cell(*pos) if pos is not None else None
        if cell is not None and cell.fg_color in (color, DEFAULT_HYPERLINK_COLOR):
            cell.fg_color = None
            cell.underline = False
    if removed:
        sheet.dirty = True
    return len(removed)


@dataclass
class CommentParams:
    """Add or replace the comment on a cell.

    Attributes:
        cell: The cell (``"B2"``).
        text: The comment's text.
        author: Who wrote it.
        visible: Show it all the time rather than on hover.
        sheet: Sheet name; the active sheet when omitted.
    """

    cell: str
    text: str
    author: str = ""
    visible: bool = False
    sheet: str | None = None


@dataclass
class DeleteCommentParams:
    """Delete the comments in a range.

    Attributes:
        range: The cells whose comments go.
        sheet: Sheet name; the active sheet when omitted.
    """

    range: str
    sheet: str | None = None


@dataclass
class HyperlinkParams:
    """Link cells.

    Attributes:
        range: The cells to link.
        target: An address (``https://...``, ``mailto:...``) or file path.
        location: A place in this workbook (``"Sheet2!A1"``) instead of, or
            inside, ``target``.
        display: Text to show in empty cells, or in the cell when it is one.
        tooltip: Text shown when hovering over the link.
        sheet: Sheet name; the active sheet when omitted.
    """

    range: str
    target: str = ""
    location: str = ""
    display: str = ""
    tooltip: str = ""
    sheet: str | None = None


@dataclass
class DeleteHyperlinkParams:
    """Remove the links in a range.

    Attributes:
        range: The cells whose links go.
        sheet: Sheet name; the active sheet when omitted.
    """

    range: str
    sheet: str | None = None


def set_comment(session: DocumentSession, params: CommentParams) -> dict[str, Any]:
    """Body of ``ledger.comment.set``."""
    led = ledger(session)
    sheet = cell_sheet_of(session, params.sheet)
    r, c = parse_point(params.cell)
    check_sheet(sheet, "objects", rects=[(r, c, r, c)])
    with led.undoable_edit("comment", sheet=sheet, scope=scope_of((r, c, r, c))) as target:
        target.set_comment(r, c, params.text, params.author, params.visible)
        target.dirty = True
    return {"sheet": sheet.name, "cell": cell_name(r, c)}


def delete_comments(session: DocumentSession, params: DeleteCommentParams) -> dict[str, Any]:
    """Body of ``ledger.comment.delete``."""
    led = ledger(session)
    sheet = cell_sheet_of(session, params.sheet)
    rect = parse_rect(params.range)
    check_sheet(sheet, "objects", rects=[rect])
    r1, c1, r2, c2 = rect
    keys = [k for k in sheet.comments if r1 <= k[0] <= r2 and c1 <= k[1] <= c2]
    if keys:
        with led.undoable_edit("comment", sheet=sheet, scope=scope_of(rect)) as target:
            for key in keys:
                target.delete_comment(*key)
            target.dirty = True
    return {"sheet": sheet.name, "deleted": [cell_name(*k) for k in sorted(keys)]}


def set_hyperlink(session: DocumentSession, params: HyperlinkParams) -> dict[str, Any]:
    """Body of ``ledger.hyperlink.set``."""
    if not (params.target or params.location):
        raise CommandError(ERROR_INVALID_PARAMS, "Give a target or a location to link to")
    led = ledger(session)
    sheet = cell_sheet_of(session, params.sheet)
    rect = parse_rect(params.range)
    require_cells(rect)
    if (rect[2] - rect[0] + 1) * (rect[3] - rect[1] + 1) > 10_000:
        raise CommandError(ERROR_INVALID_PARAMS, "Link at most 10000 cells at a time")
    check_sheet(sheet, "insertHyperlinks", rects=[rect])
    data = {
        "target": params.target,
        "location": params.location,
        "display": params.display,
        "tooltip": params.tooltip,
    }
    with led.undoable_edit("hyperlink", sheet=sheet, scope=scope_of(rect)) as target:
        count = link_cells(target, rect, data, hyperlink_color(led.workbook))
    return {"sheet": sheet.name, "range": a1(rect), "cells": count}


def delete_hyperlinks(session: DocumentSession, params: DeleteHyperlinkParams) -> dict[str, Any]:
    """Body of ``ledger.hyperlink.delete``."""
    led = ledger(session)
    sheet = cell_sheet_of(session, params.sheet)
    rect = parse_rect(params.range)
    check_sheet(sheet, "insertHyperlinks", rects=[rect])
    count = 0
    if any(_inside(lk, rect) for lk in sheet.links):
        with led.undoable_edit("hyperlink", sheet=sheet, scope=scope_of(rect)) as target:
            count = unlink_cells(target, rect, hyperlink_color(led.workbook))
    return {"sheet": sheet.name, "range": a1(rect), "removed": count}


def commands() -> list[CommandSpec]:
    """The comment and hyperlink commands."""
    return [
        CommandSpec(
            name="ledger.comment.set",
            label="插入批注",
            run=set_comment,
            params_model=CommentParams,
            kind=SPREADSHEET,
            summary="添加或替换单元格批注",
        ),
        CommandSpec(
            name="ledger.comment.delete",
            label="删除批注",
            run=delete_comments,
            params_model=DeleteCommentParams,
            kind=SPREADSHEET,
            summary="删除区域中的批注",
        ),
        CommandSpec(
            name="ledger.hyperlink.set",
            label="超链接",
            run=set_hyperlink,
            params_model=HyperlinkParams,
            kind=SPREADSHEET,
            summary="为单元格添加超链接",
        ),
        CommandSpec(
            name="ledger.hyperlink.delete",
            label="取消超链接",
            run=delete_hyperlinks,
            params_model=DeleteHyperlinkParams,
            kind=SPREADSHEET,
            summary="删除区域中的超链接",
        ),
    ]
