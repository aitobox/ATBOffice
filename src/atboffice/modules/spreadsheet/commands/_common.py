# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Helpers shared by Ledger's command groups (#690).

Every Ledger command names its target the way a person reads a workbook: a
sheet by name (the active sheet when omitted) and a range in A1 notation.
These helpers turn that into the sheet object and 0-based coordinates, and
turn a bad name or range into an ``invalid_params`` error an agent can act on.
"""

from __future__ import annotations

from typing import Any

from atboffice.control.commands import ERROR_FAILED, ERROR_INVALID_PARAMS, CommandError
from atboffice.control.session import ORIGIN_UI, DocumentSession
from atboffice.core.i18n import safe_tr
from atboffice.modules.spreadsheet.calc.references import cell_name, parse_cell, parse_range
from atboffice.modules.spreadsheet.commands.session import SPREADSHEET, LedgerSession
from atboffice.modules.spreadsheet.models.selection_model import SelectionRange
from atboffice.modules.spreadsheet.models.sheet_model import SheetDataModel

#: (first row, first column, last row, last column), 0-based and inclusive.
Rect = tuple[int, int, int, int]

#: Shown when a chart sheet refuses an edit of cells.
CHARTSHEET_MESSAGE = "图表工作表没有单元格，不能执行此操作。"

#: Commands that visit each cell refuse ranges larger than this, so a typo such
#: as ``A1:XFD1048576`` cannot stall the application.
MAX_CELLS = 1_000_000


def ledger(session: DocumentSession) -> LedgerSession:
    """``session`` as a :class:`LedgerSession`.

    Raises:
        CommandError: ``failed`` when the session is not a Ledger workbook.
    """
    if not isinstance(session, LedgerSession):
        raise CommandError(
            ERROR_FAILED,
            f"Session {session.session_id} is not a {SPREADSHEET} session",
            detail={"kind": session.kind},
        )
    return session


def sheet_of(session: DocumentSession, name: str | None) -> SheetDataModel:
    """The sheet named ``name`` (any case), or the active sheet when ``name`` is empty.

    Raises:
        CommandError: ``invalid_params`` when no sheet has that name.
    """
    led = ledger(session)
    try:
        return led.sheet(name)
    except LookupError:
        raise CommandError(
            ERROR_INVALID_PARAMS,
            f"No sheet named {name!r}",
            detail={"sheet": name, "sheets": [sh.name for sh in led.workbook.sheets]},
        ) from None


def cell_sheet_of(session: DocumentSession, name: str | None) -> SheetDataModel:
    """:func:`sheet_of` for a command that changes cells, which a chart sheet has none of.

    Without a name and with a chart sheet active, it is the first worksheet, as
    ``Worksheets(1)`` is to Excel. An edit the person makes in a window is refused
    instead: it must not change a sheet they are not looking at.

    Raises:
        CommandError: ``invalid_params`` when no sheet has that name or it is a chart sheet.
    """
    sheet = sheet_of(session, name)
    if not sheet.is_chartsheet:
        return sheet
    led = ledger(session)
    in_window = led.window is not None and led.history.current_origin == ORIGIN_UI
    if not name and not in_window:
        found = next((sh for sh in led.workbook.sheets if not sh.is_chartsheet), None)
        if found is not None:
            return found
    raise CommandError(
        ERROR_INVALID_PARAMS,
        safe_tr(CHARTSHEET_MESSAGE),
        detail={
            "sheet": sheet.name,
            "reason": "chartsheet",
            "sheets": [sh.name for sh in led.workbook.sheets if not sh.is_chartsheet],
        },
    )


def parse_rect(text: str, *, field: str = "range") -> Rect:
    """``"B2:D5"``, ``"B2"``, ``"A:C"`` or ``"2:4"`` as a 0-based rectangle.

    Raises:
        CommandError: ``invalid_params`` for anything else.
    """
    found = parse_range(str(text or ""))
    if found is None:
        raise CommandError(
            ERROR_INVALID_PARAMS,
            f"{field} must be an A1 reference such as 'B2' or 'B2:D5', not {text!r}",
            detail={field: text},
        )
    return found["r1"], found["c1"], found["r2"], found["c2"]


def parse_point(text: str, *, field: str = "cell") -> tuple[int, int]:
    """``"B2"`` as a 0-based (row, column).

    Raises:
        CommandError: ``invalid_params`` for anything that is not one cell.
    """
    found = parse_cell(str(text or ""))
    if found is None:
        raise CommandError(
            ERROR_INVALID_PARAMS,
            f"{field} must be one cell in A1 notation such as 'B2', not {text!r}",
            detail={field: text},
        )
    return found["r"], found["c"]


def a1(rect: Rect) -> str:
    """``rect`` in A1 notation."""
    r1, c1, r2, c2 = rect
    first = cell_name(r1, c1)
    return first if (r1, c1) == (r2, c2) else f"{first}:{cell_name(r2, c2)}"


def cell_count(rect: Rect) -> int:
    """How many cells ``rect`` covers."""
    return (rect[2] - rect[0] + 1) * (rect[3] - rect[1] + 1)


def is_whole_lines(sheet: SheetDataModel, rect: Rect) -> bool:
    """Whether ``rect`` spans whole rows or whole columns of ``sheet``."""
    geo = sheet.geometry
    return (rect[0] <= 0 and rect[2] >= geo.max_rows - 1) or (
        rect[1] <= 0 and rect[3] >= geo.max_cols - 1
    )


def require_cells(rect: Rect, *, field: str = "range") -> None:
    """Refuse a rectangle too large to visit cell by cell.

    Raises:
        CommandError: ``invalid_params``.
    """
    if cell_count(rect) > MAX_CELLS:
        raise CommandError(
            ERROR_INVALID_PARAMS,
            f"{field} {a1(rect)} covers more than {MAX_CELLS} cells",
            detail={field: a1(rect)},
        )


def scope_of(rect: Rect, margin: int = 0) -> list[SelectionRange]:
    """The undo scope for an edit of ``rect``: the rectangle grown by ``margin``."""
    r1, c1, r2, c2 = rect
    return [SelectionRange(max(0, r1 - margin), max(0, c1 - margin), r2 + margin, c2 + margin)]


def cells_in(sheet: SheetDataModel, rect: Rect) -> list[tuple[int, int]]:
    """Every (row, column) of ``rect``; only stored cells when it spans whole lines."""
    r1, c1, r2, c2 = rect
    if is_whole_lines(sheet, rect) or cell_count(rect) > MAX_CELLS:
        return [(r, c) for (r, c) in sheet.cells if r1 <= r <= r2 and c1 <= c <= c2]
    return [(r, c) for r in range(r1, r2 + 1) for c in range(c1, c2 + 1)]


def recalc(session: LedgerSession, sheet: SheetDataModel, cells: list[tuple[int, int]]) -> None:
    """Bring formulas that read ``cells`` up to date."""
    session.recalculate(sheet, cells)


def plain(value: Any) -> Any:
    """``value`` as something JSON can carry (numbers, text, booleans, None)."""
    if value is None or isinstance(value, bool | int | float | str):
        return value
    return str(value)
