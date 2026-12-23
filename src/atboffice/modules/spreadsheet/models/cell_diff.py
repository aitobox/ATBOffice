# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Copies of the parts of a sheet an edit may change, and the cells that changed.

Ledger records an edit as the cells that differ before and after it, plus the
small whole-sheet parts (merges, comments, links, validations, conditional
formats, geometry, row and column styles) that changed. These helpers make
those copies; they are plain model code, shared by the grid view and by the
QtWidget-free :class:`~atboffice.modules.spreadsheet.commands.session.SpreadsheetDiffRecorder`.
"""

from __future__ import annotations

import copy
from typing import Any

from atboffice.modules.spreadsheet.models.row_heights import restore_row_records, row_records
from atboffice.modules.spreadsheet.models.selection_model import SelectionRange
from atboffice.modules.spreadsheet.models.sheet_model import CellComment, CellData

CellKey = tuple[int, int]

#: The whole-sheet parts compared before and after an edit, in the order they
#: are recorded.
SHEET_PARTS: tuple[str, ...] = (
    "merges",
    "comments",
    "links",
    "data_validations",
    "conditional_formats",
    "row_heights",
    "row_records",
    "geometry",
    "styles",
)


def cell_delta(
    before: dict[CellKey, CellData], after: dict[CellKey, CellData]
) -> tuple[dict[CellKey, CellData | None], dict[CellKey, CellData | None]]:
    """The cells that differ between two copies, as (old values, new values).

    A missing cell is recorded as None on that side.
    """
    old: dict[CellKey, CellData | None] = {}
    new: dict[CellKey, CellData | None] = {}
    for key in before.keys() | after.keys():
        a, b = before.get(key), after.get(key)
        if a is None and b is None:
            continue
        if a is not None and b is not None and vars(a) == vars(b):
            continue
        old[key] = a
        new[key] = b
    return old, new


def copy_comments(model: Any) -> dict[Any, Any]:
    """The sheet's cell comments, copied."""
    comments = getattr(model, "comments", None)
    if not comments:
        return {}
    return {k: CellComment(**v.__dict__) for k, v in comments.items()}


def copy_links(model: Any) -> list[Any]:
    """The sheet's hyperlinks, copied."""
    return [dict(lk) if isinstance(lk, dict) else lk for lk in getattr(model, "links", None) or []]


def copy_styles(model: Any) -> tuple[dict[int, CellData], dict[int, CellData]]:
    """Row and column styles (whole-row/column formatting), for undo."""
    return (
        {k: v.clone() for k, v in getattr(model, "row_styles", {}).items()},
        {k: v.clone() for k, v in getattr(model, "col_styles", {}).items()},
    )


def geometry_state(geo: Any) -> tuple[dict[int, int], int, frozenset[int], frozenset[int]]:
    """Column widths, standard width and hidden rows/columns, for undo."""
    return (
        dict(geo.custom_col_widths),
        geo.default_col_width,
        frozenset(geo.hidden_rows),
        frozenset(geo.hidden_cols),
    )


def clone_cells(model: Any, scope: list[SelectionRange] | None) -> dict[CellKey, CellData]:
    """Clones of the cells inside ``scope`` (every cell when ``scope`` is None)."""
    cells = model.cells
    if scope is None:
        return {k: v.clone() for k, v in cells.items()}
    out: dict[CellKey, CellData] = {}
    for rg in scope:
        area = (rg.max_r - rg.min_r + 1) * (rg.max_c - rg.min_c + 1)
        if area <= len(cells):
            for r in range(rg.min_r, rg.max_r + 1):
                for c in range(rg.min_c, rg.max_c + 1):
                    cell = cells.get((r, c))
                    if cell is not None:
                        out[(r, c)] = cell.clone()
        else:
            for (r, c), cell in cells.items():
                if rg.min_r <= r <= rg.max_r and rg.min_c <= c <= rg.max_c:
                    out[(r, c)] = cell.clone()
    return out


def sheet_parts(model: Any) -> dict[str, Any]:
    """Copies of the whole-sheet parts named in :data:`SHEET_PARTS`."""
    return {
        "merges": list(model.merges),
        "comments": copy_comments(model),
        "links": copy_links(model),
        "data_validations": copy.deepcopy(model.data_validations),
        "conditional_formats": copy.deepcopy(model.conditional_formats),
        "row_heights": dict(model.geometry.custom_row_heights),
        "row_records": row_records(model),
        "geometry": geometry_state(model.geometry),
        "styles": copy_styles(model),
    }


def apply_side(model: Any, entry: dict[str, Any], *, undo: bool) -> set[str]:
    """Put ``model`` back to the ``before`` (undo) or ``after`` (redo) side of ``entry``.

    Only the model is touched. Returns the names of what was restored
    (``"cells"`` and any of :data:`SHEET_PARTS`), so a view can refresh what it
    shows and a session can decide whether to recalculate.
    """
    side = "before" if undo else "after"
    restored: set[str] = set()
    cells = entry.get(f"{side}_delta_cells")
    if cells is not None:
        for key, cell in cells.items():
            if cell is None:
                model.cells.pop(key, None)
            else:
                model.cells[key] = cell.clone()
        if cells:
            restored.add("cells")
    if f"{side}_merges" in entry:
        model.merges = list(entry[f"{side}_merges"])
        restored.add("merges")
    if hasattr(model, "links") and f"{side}_links" in entry:
        model.links = [dict(lk) if isinstance(lk, dict) else lk for lk in entry[f"{side}_links"]]
        restored.add("links")
    for key in ("data_validations", "conditional_formats"):
        if f"{side}_{key}" in entry:
            setattr(model, key, copy.deepcopy(entry[f"{side}_{key}"]))
            restored.add(key)
    if f"{side}_geometry" in entry:
        widths, default_w, hidden_r, hidden_c = entry[f"{side}_geometry"]
        geo = model.geometry
        geo.custom_col_widths = dict(widths)
        geo.default_col_width = default_w
        geo.hidden_rows = set(hidden_r)
        geo.hidden_cols = set(hidden_c)
        restored.add("geometry")
    if f"{side}_styles" in entry:
        rows, cols = entry[f"{side}_styles"]
        model.row_styles = {k: v.clone() for k, v in rows.items()}
        model.col_styles = {k: v.clone() for k, v in cols.items()}
        restored.add("styles")
    if f"{side}_row_heights" in entry:
        model.geometry.custom_row_heights = dict(entry[f"{side}_row_heights"])
        restored.add("row_heights")
    if f"{side}_row_records" in entry:
        restore_row_records(model, entry[f"{side}_row_records"])
        restored.add("row_records")
    if hasattr(model, "comments") and f"{side}_comments" in entry:
        model.comments = {
            k: CellComment(**v.__dict__) for k, v in entry[f"{side}_comments"].items()
        }
        restored.add("comments")
    return restored
