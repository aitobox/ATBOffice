# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Structural edits of a worksheet: inserting and deleting rows, columns and cells.

Every function here moves *everything* that is addressed by cell position, not just
cell contents: formulas on every sheet (through :func:`calc.references.adjust`),
defined names, merges, comments, hyperlinks, conditional formats, data validations,
the AutoFilter, tables, row/column sizes and hidden flags, outline levels and
floating objects. Renaming a sheet rewrites every formula and defined name that
names it.

:func:`capture` / :func:`restore` snapshot that whole state so the caller can
record one undo step for the edit.
"""

from __future__ import annotations

import copy
import logging
from collections.abc import Callable
from dataclasses import replace
from types import SimpleNamespace
from typing import Any

from atboffice.modules.spreadsheet.calc.grid_spill import (
    DYNAMIC_ARRAYS,
    FILE_ARRAYS,
    file_array_rect,
)
from atboffice.modules.spreadsheet.calc.name_offsets import moves_cols, moves_rows
from atboffice.modules.spreadsheet.calc.references import (
    MAXC,
    MAXR,
    adjust,
    cell_name,
    map_ast,
    parse_range,
    range_name,
    rename_sheet,
)
from atboffice.modules.spreadsheet.calc.tokens import AreaRefNode, ASTNode, CellRefNode
from atboffice.modules.spreadsheet.models import sparklines
from atboffice.modules.spreadsheet.models.excel_units import COL_WIDTH_TEXT
from atboffice.modules.spreadsheet.models.row_heights import ROW_KEYS, remap_rows

logger = logging.getLogger(__name__)

Rect = tuple[int, int, int, int]

# Sheet attributes a structural edit can change; captured for undo.
_SHEET_ATTRS = (
    "cells",
    "merges",
    "comments",
    "links",
    "conditional_formats",
    "data_validations",
    "auto_filter",
    "tables",
    "drawings",
    "form_controls",
    "pivot_views",
    "invalid_circles",
    "edit_ranges",
    "change_base",
    "sparklines",
    "row_fills",
    "row_styles",
)
# Records of plain values, which a shallow copy keeps
_OUTLINE_KEYS = ("outline_rows", "outline_cols", COL_WIDTH_TEXT)
# Attributes that hold cell content; a light capture (``cells=False``) skips them.
_CELL_ATTRS = frozenset(
    {"cells", "merges", "comments", "links", "conditional_formats", "data_validations", "tables"}
    | {"change_base", "sparklines"}
)
# Sheet-level settings that commands such as Page Setup or Freeze Panes change.
_STATE_ATTRS = ("freeze_rows", "freeze_cols", "view_state", "pivot_reports")
# {row: index of its format in the opened file} (``<row s customFormat>``)
_ROW_XFS = "xlsx_row_xfs"
_STATE_EXTRA_KEYS = ("print_setup", _ROW_XFS, *ROW_KEYS)
# Where array formulas stand and spill; they move and are restored with the cells.
_ARRAY_KEYS = ("_spills", "_array_formulas", FILE_ARRAYS, DYNAMIC_ARRAYS)


class StructureError(ValueError):
    """The edit would split a merged range or a table, so it is refused."""


# --------------------------------------------------------------------- snapshot


def capture(
    workbook: Any, sheets: list[Any] | None = None, *, cells: bool = True
) -> dict[str, Any]:
    """Deep copy of everything a structural edit or sheet rename can change.

    With ``cells=False`` cell content is left out: enough for commands that
    change only sheet settings, outlines, filters, drawings or the sheet list.
    """
    if sheets is None:
        sheets = list(getattr(workbook, "sheets", None) or [])
    snap: dict[str, Any] = {"sheets": []}
    if workbook is not None and hasattr(workbook, "sheets"):
        snap["sheet_list"] = list(workbook.sheets)
    for sh in sheets:
        geo = sh.geometry
        attrs = [a for a in _SHEET_ATTRS if cells or a not in _CELL_ATTRS]
        attrs += list(_STATE_ATTRS)
        state = {a: copy.deepcopy(getattr(sh, a)) for a in attrs if hasattr(sh, a)}
        state["extra_state"] = {
            k: copy.deepcopy(sh.extra[k]) for k in _STATE_EXTRA_KEYS if k in sh.extra
        }
        if cells:
            state["arrays"] = {k: copy.copy(sh.extra[k]) for k in _ARRAY_KEYS if k in sh.extra}
        state["name"] = sh.name
        state["geometry"] = (
            dict(geo.custom_row_heights),
            dict(geo.custom_col_widths),
            set(geo.hidden_rows),
            set(geo.hidden_cols),
        )
        state["outline"] = {k: dict(sh.extra[k]) for k in _OUTLINE_KEYS if k in sh.extra}
        snap["sheets"].append((sh, state))
    if workbook is not None:
        extra = getattr(workbook, "extra", {})
        snap["defined_names"] = extra.get("defined_names")
        snap["external_links"] = extra.get("external_links")
    return snap


def restore(workbook: Any, snap: dict[str, Any]) -> None:
    """Put the sheets back to a :func:`capture` (the snapshot stays reusable)."""
    if workbook is not None and "sheet_list" in snap:
        _restore_sheet_list(workbook, snap["sheet_list"])
    for sh, state in snap["sheets"]:
        for a in (*_SHEET_ATTRS, *_STATE_ATTRS):
            if a == "change_base" and a in state:
                _restore_change_base(sh, state[a])
            elif a in state:
                setattr(sh, a, copy.deepcopy(state[a]))
        for k in _STATE_EXTRA_KEYS:
            if k in state.get("extra_state", {}):
                sh.extra[k] = copy.deepcopy(state["extra_state"][k])
            elif "extra_state" in state:
                sh.extra.pop(k, None)
        if "arrays" in state:
            for k in _ARRAY_KEYS:
                if k in state["arrays"]:
                    sh.extra[k] = copy.copy(state["arrays"][k])
                else:
                    sh.extra.pop(k, None)
        if sh.name != state["name"]:
            old_name, sh.name = sh.name, state["name"]
            signal = getattr(workbook, "sheet_renamed", None)
            if signal is not None and hasattr(workbook, "sheet_index"):
                signal.emit(workbook.sheet_index(sh), old_name, sh.name)
        geo = sh.geometry
        rows, cols, hr, hc = state["geometry"]
        geo.custom_row_heights = dict(rows)
        geo.custom_col_widths = dict(cols)
        geo.hidden_rows = set(hr)
        geo.hidden_cols = set(hc)
        for k in _OUTLINE_KEYS:
            if k in state["outline"]:
                sh.extra[k] = dict(state["outline"][k])
            else:
                sh.extra.pop(k, None)
        sh.dirty = True
    if workbook is not None and "defined_names" in snap:
        if snap["defined_names"] is None:
            workbook.extra.pop("defined_names", None)
        else:
            workbook.extra["defined_names"] = snap["defined_names"]
    if workbook is not None and "external_links" in snap:
        if snap["external_links"] is None:
            workbook.extra.pop("external_links", None)
        else:
            workbook.extra["external_links"] = list(snap["external_links"])


def _restore_change_base(sheet: Any, base: dict[Any, Any] | None) -> None:
    """Undo of an edit does not begin or stop tracking changes; that is no edit."""
    if sheet.change_base is None:
        return
    if base is not None:
        sheet.change_base = copy.deepcopy(base)
        return
    # Undone to before tracking began, so nothing has changed since then.
    from atboffice.modules.spreadsheet.models.tracked_changes import snapshot

    sheet.change_base = snapshot(sheet)


def _restore_sheet_list(workbook: Any, sheets: list[Any]) -> None:
    """Remove sheets added since the capture and put back the ones removed."""
    for sh in list(workbook.sheets):
        if sh not in sheets and len(workbook.sheets) > 1:
            workbook.remove_sheet(workbook.sheet_index(sh))
    for index, sh in enumerate(sheets):
        if sh not in workbook.sheets:
            workbook.add_sheet(name=sh.name, index=index, sheet=sh)


# ------------------------------------------------------------------ primitives


def _mover(at: int, n: int) -> Callable[[int], int | None]:
    """Index map for inserting (n > 0) or deleting (n < 0) |n| lines at ``at``."""
    cnt = abs(n)

    def mv(x: int) -> int | None:
        if n > 0:
            return x + cnt if x >= at else x
        if x < at:
            return x
        if x >= at + cnt:
            return x - cnt
        return None

    return mv


def _span(lo: int, hi: int, at: int, n: int) -> tuple[int, int] | None:
    """Map an inclusive 1-D span; None when it was deleted entirely."""
    cnt = abs(n)
    if n > 0:
        return (lo + cnt if lo >= at else lo, hi + cnt if hi >= at else hi)
    d0, d1 = at, at + cnt - 1
    if hi < d0:
        return (lo, hi)
    if lo > d1:
        return (lo - cnt, hi - cnt)
    if lo >= d0 and hi <= d1:
        return None
    return (lo if lo < d0 else d0, hi - cnt if hi > d1 else d0 - 1)


class _Op:
    """One structural edit: ``n`` lines at ``at`` along ``axis`` ("r" or "c").

    ``band`` limits it to a block of the other axis (insert/delete cells); None
    means whole rows or columns.
    """

    def __init__(self, axis: str, at: int, n: int, band: tuple[int, int] | None = None) -> None:
        self.axis = axis
        self.at = at
        self.n = n
        self.band = band
        self.mv = _mover(at, n)

    def in_band(self, lo: int, hi: int) -> bool:
        return self.band is None or (lo >= self.band[0] and hi <= self.band[1])

    def point(self, r: int, c: int) -> tuple[int, int] | None:
        if self.axis == "r":
            if not self.in_band(c, c):
                return (r, c)
            nr = self.mv(r)
            return None if nr is None else (nr, c)
        if not self.in_band(r, r):
            return (r, c)
        nc = self.mv(c)
        return None if nc is None else (r, nc)

    def rect(self, rect: Rect) -> Rect | None:
        r1, c1, r2, c2 = rect
        if self.axis == "r":
            if not self.in_band(c1, c2):
                return rect
            s = _span(r1, r2, self.at, self.n)
            return None if s is None else (s[0], c1, min(s[1], MAXR - 1), c2)
        if not self.in_band(r1, r2):
            return rect
        s = _span(c1, c2, self.at, self.n)
        return None if s is None else (r1, s[0], r2, min(s[1], MAXC - 1))

    def straddles(self, rect: Rect) -> bool:
        """True when a band edit cuts through ``rect`` (a merge or table)."""
        if self.band is None:
            return False
        r1, c1, r2, c2 = rect
        lo, hi = (c1, c2) if self.axis == "r" else (r1, r2)
        start, end = (r1, r2) if self.axis == "r" else (c1, c2)
        overlaps = not (hi < self.band[0] or lo > self.band[1])
        affected = end >= self.at
        return overlaps and affected and not self.in_band(lo, hi)


def _adjust_formula(
    text: str, op: _Op, target: str, home: str | None, *, of_name: bool = False
) -> str | None:
    """``text`` with references into ``target`` moved by ``op``; None when unchanged.

    ``of_name``: the formula of a defined name, whose relative references are distances
    from the cell using the name, and stay as they are.
    """
    from atboffice.modules.spreadsheet.calc.parser import parse, to_text

    try:
        ast = parse(text)
    except Exception:
        return None
    spec = {"axis": op.axis, "at": op.at, "n": op.n, "sheet": target}
    changed = False

    def mapper(node: ASTNode) -> ASTNode | None:
        nonlocal changed
        if not isinstance(node, (CellRefNode, AreaRefNode)):
            return None
        if of_name and (moves_rows(node) if op.axis == "r" else moves_cols(node)):
            return None
        if op.band is not None:
            if isinstance(node, CellRefNode):
                lo = hi = node.c if op.axis == "r" else node.r
            else:
                if node.kind:
                    return None
                lo, hi = (node.c1, node.c2) if op.axis == "r" else (node.r1, node.r2)
            if not op.in_band(lo, hi):
                return None
        new, ch = adjust(node, spec, home)
        if ch:
            changed = True
            return new
        return None

    out = map_ast(ast, mapper)
    if not changed or out is None:
        return None
    prefix = "=" if text.startswith("=") else ""
    return prefix + to_text(out)


def _sqref(ranges: list[Rect]) -> str:
    return " ".join(range_name({"r1": a, "c1": b, "r2": c, "c2": d}) for a, b, c, d in ranges)


def _map_ranges(obj: Any, op: _Op) -> bool:
    """Move ``obj.ranges`` (CF / DV); False when every range was deleted."""
    out = [nr for rg in obj.ranges if (nr := op.rect(tuple(rg))) is not None]
    if out != [tuple(r) for r in obj.ranges]:
        obj.ranges = out
        if hasattr(obj, "sqref"):
            obj.sqref = _sqref(out)
    return bool(out)


# ------------------------------------------------------------------ the edit


def _apply(workbook: Any, sheet: Any, op: _Op) -> None:
    for rect in list(sheet.merges) + [(t.r1, t.c1, t.r2, t.c2) for t in sheet.tables]:
        if op.straddles(rect):
            raise StructureError(rect)

    # Formulas on every sheet, then defined names.
    sheets = list(getattr(workbook, "sheets", None) or [sheet])
    arrays = _unedited_arrays(sheets)
    for sh in sheets:
        for cell in sh.cells.values():
            if cell.formula:
                new = _adjust_formula(cell.formula, op, sheet.name, sh.name)
                if new is not None:
                    cell.formula = new
    _update_array_texts(arrays)
    if workbook is not None:
        _adjust_defined_names(
            workbook,
            lambda t, offsets: _adjust_formula(t, op, sheet.name, None, of_name=offsets),
        )
    for sh in sheets:
        _adjust_chart_sources(sh, lambda t, home=sh.name: _adjust_formula(t, op, sheet.name, home))
        sparklines.rewrite(sh, lambda t, home=sh.name: _adjust_formula(t, op, sheet.name, home))
    sparklines.move(sheet, op.point)

    # Cells and comments.
    cells = {}
    for (r, c), cell in sheet.cells.items():
        p = op.point(r, c)
        if p is not None:
            cells[p] = cell
    sheet.cells = cells
    _shift_arrays(sheet, op)
    sheet.comments = {
        p: cm for (r, c), cm in sheet.comments.items() if (p := op.point(r, c)) is not None
    }

    for sh in sheets:
        base = getattr(sh, "change_base", None)
        if base is None:
            continue
        moved = {}
        for (r, c), (value, formula, runs) in base.items():
            at = op.point(r, c) if sh is sheet else (r, c)
            if at is not None:
                new = _adjust_formula(formula, op, sheet.name, sh.name) if formula else None
                moved[at] = (value, new if new is not None else formula, runs)
        sh.change_base = moved
    for er in getattr(sheet, "edit_ranges", None) or ():
        er.rects = [nr for rect in er.rects if (nr := op.rect(rect)) is not None]
    sheet.edit_ranges = [er for er in getattr(sheet, "edit_ranges", None) or () if er.rects]

    # Merges: deleted or shrunk to one cell -> dropped.
    merges = []
    for m in sheet.merges:
        nm = op.rect(m)
        if nm is not None and (nm[0] != nm[2] or nm[1] != nm[3]):
            merges.append(nm)
    sheet.merges = merges

    # Hyperlinks.
    links = []
    for lk in sheet.links:
        if not isinstance(lk, dict):
            links.append(lk)
            continue
        lk = dict(lk)
        if "r" in lk and "c" in lk:
            p = op.point(int(lk["r"]), int(lk["c"]))
            if p is None:
                continue
            lk["r"], lk["c"] = p
        if lk.get("ref"):
            rg = parse_range(str(lk["ref"]))
            if rg is not None:
                nr = op.rect((rg["r1"], rg["c1"], rg["r2"], rg["c2"]))
                if nr is None:
                    continue
                lk["ref"] = range_name({"r1": nr[0], "c1": nr[1], "r2": nr[2], "c2": nr[3]})
        links.append(lk)
    sheet.links = links

    sheet.conditional_formats = [cf for cf in sheet.conditional_formats if _map_ranges(cf, op)]
    sheet.data_validations = [dv for dv in sheet.data_validations if _map_ranges(dv, op)]
    sheet.invalid_circles = []

    af = sheet.auto_filter
    if af is not None:
        nr = op.rect((af.r1, af.c1, af.r2, af.c2))
        if nr is None:
            sheet.auto_filter = None
        else:
            if op.axis == "c" and op.band is None:
                cols = {}
                for off, crit in af.cols.items():
                    nc = op.mv(af.c1 + off)
                    if nc is not None:
                        cols[nc - nr[1]] = crit
                af.cols = cols
            af.r1, af.c1, af.r2, af.c2 = nr
            af.filtered_rows = {
                p[0] for r in af.filtered_rows if (p := op.point(r, af.c1)) is not None
            }

    tables = []
    for t in sheet.tables:
        nr = op.rect((t.r1, t.c1, t.r2, t.c2))
        if nr is None:
            continue
        t.r1, t.c1, t.r2, t.c2 = nr
        t.ref = range_name({"r1": nr[0], "c1": nr[1], "r2": nr[2], "c2": nr[3]})
        tables.append(t)
    sheet.tables = tables

    if op.band is None:
        _shift_lines(sheet, op)
    _shift_drawings(sheet, op)
    _shift_pivot_views(sheet, op)
    _shift_pivot_reports(sheet, op)
    sheet.dirty = True


def _unedited_arrays(sheets: list[Any]) -> list[tuple[Any, int, int, Any]]:
    """(sheet, r, c, cell) of the array formulas that are still as their file has them."""
    return [
        (sh, r, c, sh.get_cell(r, c))
        for sh in sheets
        for r, c in sh.extra.get(FILE_ARRAYS) or {}
        if file_array_rect(sh, r, c) is not None
    ]


def _update_array_texts(arrays: list[tuple[Any, int, int, Any]]) -> None:
    """Follow a rewrite of references, which does not make them ordinary formulas."""
    for sh, r, c, cell in arrays:
        known = sh.extra[FILE_ARRAYS]
        known[(r, c)] = (known[(r, c)][0], cell.formula)


def _shift_arrays(sheet: Any, op: _Op) -> None:
    """Array formulas and their spilled values follow the moved cells."""
    extra = sheet.extra
    for cell in sheet.cells.values():
        if cell.spill_origin is not None:
            cell.spill_origin = op.point(*cell.spill_origin)  # None: its formula is gone

    def moved(anchor: tuple[int, int], end: tuple[int, int]) -> Rect | None:
        at = op.point(*anchor)
        rect = op.rect((*anchor, *end))
        return (*at, *rect[2:]) if at is not None and rect is not None else None

    if "_spills" in extra:
        rects = [moved(at, end) for at, end in extra["_spills"].items()]
        extra["_spills"] = {rect[:2]: rect[2:] for rect in rects if rect is not None}
    if "_array_formulas" in extra:
        rects = [moved(at, rect[2:]) for at, rect in extra["_array_formulas"].items()]
        extra["_array_formulas"] = {rect[:2]: rect for rect in rects if rect is not None}
    if FILE_ARRAYS in extra:
        known = {}
        for at, (ref, text) in extra[FILE_ARRAYS].items():
            rg = parse_range(ref)
            rect = moved(at, (rg["r2"], rg["c2"])) if rg is not None else None
            if rect is not None:
                known[rect[:2]] = (f"{cell_name(*rect[:2])}:{cell_name(*rect[2:])}", text)
        extra[FILE_ARRAYS] = known
    if DYNAMIC_ARRAYS in extra:
        points = [op.point(*at) for at in extra[DYNAMIC_ARRAYS]]
        extra[DYNAMIC_ARRAYS] = {at for at in points if at is not None}


def _shift_lines(sheet: Any, op: _Op) -> None:
    """Whole rows/columns: sizes, hidden flags and outline levels follow."""
    geo = sheet.geometry
    if op.axis == "r":
        geo.custom_row_heights = _remap_dict(geo.custom_row_heights, op.mv)
        geo.hidden_rows = {y for x in geo.hidden_rows if (y := op.mv(x)) is not None}
        remap_rows(sheet, op.mv)
        if _ROW_XFS in sheet.extra:
            sheet.extra[_ROW_XFS] = _remap_dict(sheet.extra[_ROW_XFS], op.mv)
        sheet.row_fills = _remap_dict(sheet.row_fills, op.mv)
        sheet.row_styles = _remap_dict(sheet.row_styles, op.mv)
        key = "outline_rows"
    else:
        geo.custom_col_widths = _remap_dict(geo.custom_col_widths, op.mv)
        geo.hidden_cols = {y for x in geo.hidden_cols if (y := op.mv(x)) is not None}
        key = "outline_cols"
        if COL_WIDTH_TEXT in sheet.extra:
            sheet.extra[COL_WIDTH_TEXT] = _remap_dict(sheet.extra[COL_WIDTH_TEXT], op.mv)
    if key in sheet.extra:
        sheet.extra[key] = _remap_dict(sheet.extra[key], op.mv)


def _remap_dict(d: dict[int, Any], mv: Callable[[int], int | None]) -> dict[int, Any]:
    return {y: v for x, v in d.items() if (y := mv(x)) is not None}


def _shift_drawings(sheet: Any, op: _Op) -> None:
    """Cell-anchored objects move with their cells; a deleted anchor snaps to ``at``."""
    for obj in [*sheet.drawings, *(getattr(sheet, "form_controls", None) or [])]:
        kind = getattr(getattr(obj, "anchor_type", None), "value", "absolute")
        if kind == "absolute":
            continue
        points = [obj.from_point] + ([obj.to_point] if kind == "twoCell" else [])
        for pt in points:
            pos = op.point(pt.row, pt.col)
            if pos is None:
                if op.axis == "r":
                    pt.row, pt.row_off = op.at, 0
                else:
                    pt.col, pt.col_off = op.at, 0
            else:
                pt.row, pt.col = pos


def _shift_pivot_views(sheet: Any, op: _Op) -> None:
    """An imported PivotTable's layout moves with its cells; cut through, it is dropped."""
    kept = []
    for view in getattr(sheet, "pivot_views", None) or []:
        top, bottom = op.point(view.r1, view.c1), op.point(view.r2, view.c2)
        if top is None or bottom is None:
            continue
        dr, dc = top[0] - view.r1, top[1] - view.c1
        if (bottom[0] - view.r2, bottom[1] - view.c2) != (dr, dc):
            continue  # rows or columns went in or out inside the table
        filters = [(cell, op.point(*cell)) for cell in view.page_cells]
        if dr or dc:
            view = view.moved(dr, dc)
        if any(new != (r + dr, c + dc) for (r, c), new in filters):
            # a row or column went in or out between the report filters and the table
            old = {(r + dr, c + dc) for (r, c), _new in filters}
            pages = [new for _cell, new in filters if new is not None]
            others = [cell for cell in view.filter_cells if cell not in old]
            marks = {cell: mark for cell, mark in view.filter_marks.items() if cell not in old}
            for (r, c), new in filters:
                if new is not None and (r + dr, c + dc) in view.filter_marks:
                    marks[new] = view.filter_marks[(r + dr, c + dc)]
            view = replace(view, page_cells=pages, filter_cells=others + pages, filter_marks=marks)
        kept.append(view)
    if hasattr(sheet, "pivot_views"):
        sheet.pivot_views = kept


def _shift_pivot_reports(sheet: Any, op: _Op) -> None:
    """A PivotTable made in Ledger moves with its cells and goes when they are all deleted.

    One that is cut through covers what is left of it until its next refresh.
    """
    kept = []
    for report in getattr(sheet, "pivot_reports", None) or []:
        r1, c1, r2, c2 = report.bbox
        rect = op.rect(report.bbox)
        if rect is None:
            continue
        dr, dc = rect[0] - r1, rect[1] - c1
        report.bbox = rect
        if (dr or dc) and (rect[2] - r2, rect[3] - c2) == (dr, dc):
            report.move_by(dr, dc)
        kept.append(report)
    if hasattr(sheet, "pivot_reports"):
        sheet.pivot_reports = kept


def _adjust_chart_sources(sheet: Any, fn: Callable[[str], str | None]) -> None:
    """Range charts keep pointing at the same cells after rows/columns move."""
    for obj in getattr(sheet, "drawings", None) or []:
        cdata = getattr(obj, "chart_data", None)
        source = cdata.get("source") if isinstance(cdata, dict) else None
        if not isinstance(source, dict):
            continue
        rng = source.get("data_range")
        if rng:
            new = fn("=" + str(rng).lstrip("="))
            if new is not None:
                source["data_range"] = new if str(rng).startswith("=") else new[1:]
        for ser in source.get("custom_series") or []:
            for key in ("name", "values", "x_values"):
                text = ser.get(key)
                if isinstance(text, str) and text.startswith("="):
                    new = fn(text)
                    if new is not None:
                        ser[key] = new


def _adjust_defined_names(workbook: Any, fn: Callable[[str, bool], str | None]) -> None:
    """Rewrite the formulas of names by ``fn(formula, whether relative references in it
    are distances)``. Print areas and the like always mean the cells they say."""
    from atboffice.modules.spreadsheet.models import defined_names

    names = defined_names.read(workbook)
    changed = False
    for dn in names:
        new = fn(dn.ref, not dn.name.lower().startswith("_xlnm."))
        if new is not None:
            dn.ref = new
            changed = True
    if changed:
        defined_names.write(workbook, names)


# -------------------------------------------------------------------- public API


def shift_rows(workbook: Any, sheet: Any, at: int, n: int) -> None:
    """Insert (n > 0) or delete (n < 0) whole rows at 0-based row ``at``."""
    _apply(workbook, sheet, _Op("r", at, n))


def shift_cols(workbook: Any, sheet: Any, at: int, n: int) -> None:
    """Insert (n > 0) or delete (n < 0) whole columns at 0-based column ``at``."""
    _apply(workbook, sheet, _Op("c", at, n))


def shift_cells(workbook: Any, sheet: Any, rect: Rect, mode: str) -> None:
    """Insert or delete the cells of ``rect``, moving their neighbours.

    ``mode`` is ``"down"`` / ``"right"`` (insert) or ``"up"`` / ``"left"`` (delete).
    Raises :class:`StructureError` when the move would split a merged range or table.
    """
    r1, c1, r2, c2 = rect
    if mode in ("down", "up"):
        n = r2 - r1 + 1
        op = _Op("r", r1, n if mode == "down" else -n, (c1, c2))
    elif mode in ("right", "left"):
        n = c2 - c1 + 1
        op = _Op("c", c1, n if mode == "right" else -n, (r1, r2))
    else:
        raise ValueError(mode)
    _apply(workbook, sheet, op)


def insert_copied(
    workbook: Any, sheet: Any, at: tuple[int, int], source: Any, src: Rect, mode: str
) -> Rect:
    """Insert room at ``at`` and copy the cells of ``src`` on sheet ``source`` into it.

    ``mode`` is ``"down"`` / ``"right"`` (the cells there move) or ``"row"`` / ``"col"``
    (whole lines move). Values, formulas, formats, merges and comments are copied; relative
    references follow the copy. Returns the filled rectangle. Raises
    :class:`StructureError` when the move would split a merged range or table.
    """
    r1, c1, r2, c2 = src
    h, w = r2 - r1 + 1, c2 - c1 + 1
    r0, c0 = at
    dest = (r0, c0, r0 + h - 1, c0 + w - 1)
    if mode == "down":
        op = _Op("r", r0, h, (c0, dest[3]))
    elif mode == "right":
        op = _Op("c", c0, w, (r0, dest[2]))
    elif mode == "row":
        op = _Op("r", r0, h)
    elif mode == "col":
        op = _Op("c", c0, w)
    else:
        raise ValueError(mode)

    def inside(r: int, c: int) -> bool:
        return r1 <= r <= r2 and c1 <= c <= c2

    # Taken before the cells move: the source may lie in what is pushed away.
    copies = {(r - r1, c - c1): v.clone() for (r, c), v in source.cells.items() if inside(r, c)}
    comments = {
        (r - r1, c - c1): copy.deepcopy(cm)
        for (r, c), cm in source.comments.items()
        if inside(r, c)
    }
    merges = [m for m in source.merges if inside(m[0], m[1]) and inside(m[2], m[3])]
    origin = (r1, c1)
    if source is sheet:
        origin = op.point(r1, c1) or origin
    _apply(workbook, sheet, op)
    from atboffice.modules.spreadsheet.calc.references import translate

    for (dr, dc), cell in copies.items():
        if cell.formula:
            formula = _adjust_formula(cell.formula, op, sheet.name, source.name) or cell.formula
            cell.formula = translate(formula, r0 - origin[0], c0 - origin[1])
        cell.spill_origin = None
        sheet.set_cell(r0 + dr, c0 + dc, cell)
    for (dr, dc), comment in comments.items():
        sheet.comments[(r0 + dr, c0 + dc)] = comment
    dr, dc = r0 - r1, c0 - c1
    sheet.merges = [*sheet.merges, *((a + dr, b + dc, c + dr, d + dc) for a, b, c, d in merges)]
    sheet.dirty = True
    return dest


def rename_sheet_refs(workbook: Any, old: str, new: str | None) -> None:
    """Rewrite formulas and defined names naming sheet ``old`` (None: sheet deleted)."""
    from atboffice.modules.spreadsheet.calc.parser import parse, to_text

    def fix(text: str) -> str | None:
        try:
            ast = parse(text)
        except Exception:
            return None
        out, changed = rename_sheet(ast, old, new)
        if not changed:
            return None
        return ("=" if text.startswith("=") else "") + to_text(out)

    arrays = _unedited_arrays(list(getattr(workbook, "sheets", None) or []))
    for sh in list(getattr(workbook, "sheets", None) or []):
        for cell in sh.cells.values():
            if cell.formula:
                fixed = fix(cell.formula)
                if fixed is not None:
                    cell.formula = fixed
        sparklines.rewrite(sh, fix)
    _update_array_texts(arrays)
    _adjust_defined_names(workbook, lambda text, _offsets: fix(text))


def _inside(rect: Rect, r: int, c: int) -> bool:
    return rect[0] <= r <= rect[2] and rect[1] <= c <= rect[3]


def _overlaps(a: Rect, b: Rect) -> bool:
    return not (a[2] < b[0] or a[0] > b[2] or a[3] < b[1] or a[1] > b[3])


def _qualify_outside(text: str, rect: Rect, sheet_name: str) -> str:
    """Give unqualified references outside ``rect`` the source sheet's name.

    A formula moved to another sheet keeps pointing at the cells it used on the
    sheet it came from, as in Excel.
    """
    from atboffice.modules.spreadsheet.calc.parser import parse, to_text

    try:
        ast = parse(text)
    except Exception:
        return text
    changed = False

    def mapper(node: ASTNode) -> ASTNode | None:
        nonlocal changed
        if not isinstance(node, (CellRefNode, AreaRefNode)) or node.sheet is not None:
            return None
        if isinstance(node, CellRefNode):
            inside = _inside(rect, node.r, node.c)
        else:
            inside = (
                not node.kind
                and _inside(rect, node.r1, node.c1)
                and _inside(rect, node.r2, node.c2)
            )
        if inside:
            return None
        changed = True
        res = copy.copy(node)
        res.sheet = sheet_name
        return res

    out = map_ast(ast, mapper)
    if not changed or out is None:
        return text
    return ("=" if text.startswith("=") else "") + to_text(out)


def move_cells(
    workbook: Any, src_sheet: Any, rect: Rect, dst_sheet: Any, dst_r: int, dst_c: int
) -> None:
    """Cut-and-paste ``rect`` of ``src_sheet`` so its top-left lands on (dst_r, dst_c).

    Contents, formats, comments, merges and hyperlinks move. Formulas *inside* the
    block keep pointing at the same cells (references into the block follow it);
    formulas elsewhere that point into the block follow it too, and references to
    destination cells that the block overwrote become ``#REF!``, as in Excel.
    """
    from atboffice.modules.spreadsheet.calc.parser import parse, to_text
    from atboffice.modules.spreadsheet.calc.references import adjust_move, ref_err

    dr, dc = dst_r - rect[0], dst_c - rect[1]
    dst: Rect = (rect[0] + dr, rect[1] + dc, rect[2] + dr, rect[3] + dc)
    same = src_sheet is dst_sheet
    if same and dr == 0 and dc == 0:
        return
    src_spec = {"r1": rect[0], "c1": rect[1], "r2": rect[2], "c2": rect[3], "sheet": src_sheet.name}
    dst_name = dst_sheet.name

    def fix(text: str, home: str, *, of_name: bool = False) -> str | None:
        try:
            ast = parse(text)
        except Exception:
            return None
        changed = False

        def lost(node: ASTNode) -> ASTNode | None:
            # References to destination cells the block overwrites are lost.
            nonlocal changed
            if not isinstance(node, CellRefNode):
                return None
            sheet = node.sheet or home
            if getattr(node, "book", None) or str(sheet).lower() != dst_name.lower():
                return None
            if _inside(dst, node.r, node.c) and not (same and _inside(rect, node.r, node.c)):
                changed = True
                return ref_err(node)
            return None

        def move(node: ASTNode) -> tuple[ASTNode, bool]:
            kept = map_ast(node, lost) or node
            return adjust_move(kept, src_spec, dr, dc, home=home, to_sheet=dst_name)

        def move_fixed(node: ASTNode) -> ASTNode | None:
            # Relative references of a name are distances from the cell using it.
            nonlocal changed
            if not isinstance(node, (CellRefNode, AreaRefNode)):
                return None
            if moves_rows(node) or moves_cols(node):
                return None
            new, moved = move(node)
            changed = changed or moved
            return new

        if of_name:
            out, moved = map_ast(ast, move_fixed) or ast, False
        else:
            out, moved = move(ast)
        if not (changed or moved):
            return None
        return ("=" if text.startswith("=") else "") + to_text(out)

    # Take the block out of the source sheet.
    moved_sparklines = sparklines.take(src_sheet, lambda r, c: _inside(rect, r, c))
    block = {
        (r - rect[0], c - rect[1]): cell
        for (r, c), cell in src_sheet.cells.items()
        if _inside(rect, r, c)
    }
    notes = {
        (r - rect[0], c - rect[1]): cm
        for (r, c), cm in src_sheet.comments.items()
        if _inside(rect, r, c)
    }
    merges = [
        (m[0] + dr, m[1] + dc, m[2] + dr, m[3] + dc)
        for m in src_sheet.merges
        if _inside(rect, m[0], m[1]) and _inside(rect, m[2], m[3])
    ]
    links = []
    kept_links = []
    for lk in src_sheet.links:
        if isinstance(lk, dict) and "r" in lk and _inside(rect, int(lk["r"]), int(lk["c"])):
            links.append({**lk, "r": int(lk["r"]) + dr, "c": int(lk["c"]) + dc})
        else:
            kept_links.append(lk)
    src_sheet.links = kept_links
    for key in [k for k in src_sheet.cells if _inside(rect, *k)]:
        del src_sheet.cells[key]
    for key in [k for k in src_sheet.comments if _inside(rect, *k)]:
        del src_sheet.comments[key]
    src_sheet.merges = [m for m in src_sheet.merges if not _overlaps(m, rect)]

    # Formulas everywhere else, and defined names.
    for sh in list(getattr(workbook, "sheets", None) or [src_sheet]):
        for cell in sh.cells.values():
            if cell.formula:
                new = fix(cell.formula, sh.name)
                if new is not None:
                    cell.formula = new
        sparklines.rewrite(sh, lambda t, home=sh.name: fix(t, home))
    if workbook is not None:
        _adjust_defined_names(workbook, lambda t, offsets: fix(t, src_sheet.name, of_name=offsets))
    for cell in block.values():
        if cell.formula:
            text = cell.formula if same else _qualify_outside(cell.formula, rect, src_sheet.name)
            new = fix(text, src_sheet.name)
            if new is not None:
                cell.formula = new
            elif text != cell.formula:
                cell.formula = text

    # Overwrite the destination.
    sparklines.take(dst_sheet, lambda r, c: _inside(dst, r, c))
    moving = SimpleNamespace(sparklines=moved_sparklines)
    sparklines.rewrite(moving, lambda t: fix(t, src_sheet.name))
    sparklines.move(moving, lambda r, c: (r + dr, c + dc))
    dst_sheet.sparklines = [*dst_sheet.sparklines, *moving.sparklines]
    for key in [k for k in dst_sheet.cells if _inside(dst, *k)]:
        del dst_sheet.cells[key]
    for key in [k for k in dst_sheet.comments if _inside(dst, *k)]:
        del dst_sheet.comments[key]
    dst_sheet.merges = [m for m in dst_sheet.merges if not _overlaps(m, dst)] + merges
    dst_sheet.links = [
        lk
        for lk in dst_sheet.links
        if not (isinstance(lk, dict) and "r" in lk and _inside(dst, int(lk["r"]), int(lk["c"])))
    ] + links
    for (i, j), cell in block.items():
        dst_sheet.cells[(dst[0] + i, dst[1] + j)] = cell
    for (i, j), cm in notes.items():
        dst_sheet.comments[(dst[0] + i, dst[1] + j)] = cm
    src_sheet.dirty = dst_sheet.dirty = True
