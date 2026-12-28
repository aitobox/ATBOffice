# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``<pane>`` and ``<selection>`` of a worksheet view, read and written (#1127)."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any
from xml.sax.saxutils import quoteattr

from atboffice.modules.spreadsheet.calc.references import cell_name, parse_cell, parse_range
from atboffice.modules.spreadsheet.models.sheet_model import SheetDataModel, SheetViewState

PANE_ATTRS = ("xSplit", "ySplit", "topLeftCell", "activePane", "state")
SELECTION_ATTRS = ("pane", "activeCell", "activeCellId", "sqref")
_PANES = ("topLeft", "topRight", "bottomLeft", "bottomRight")


def remember_panes(
    vs: SheetViewState, pane: Any, selections: Sequence[Any], attr: Callable[..., str | None]
) -> None:
    """Keep the file's ``pane`` and ``selections`` elements for the next save."""

    def values(el: Any, names: Sequence[str]) -> dict[str, str]:
        return {name: value for name in names if (value := attr(el, name))}

    vs.source_pane = values(pane, PANE_ATTRS) if pane is not None else {}
    vs.source_selections = [values(el, SELECTION_ATTRS) for el in selections]


def active_selection(selections: Sequence[Mapping[str, str]], pane: str | None) -> int:
    """Index of the selection of the active ``pane``; without one the last is shown."""
    for i, selection in enumerate(selections):
        if pane and selection.get("pane") == pane:
            return i
    return len(selections) - 1


def panes_xml(sheet: SheetDataModel) -> str:
    """``<pane>`` and ``<selection>`` elements of ``sheet``.

    Panes the person has not changed since the file was read are written as they were,
    with the selection of every pane; the active one gets the current selection.
    """
    vs = sheet.view_state
    rows = max(0, int(getattr(sheet, "freeze_rows", 0) or 0))
    cols = max(0, int(getattr(sheet, "freeze_cols", 0) or 0))
    split = sheet.extra.get("split_pane")
    if rows or cols:
        if _still_frozen_as_read(vs, rows, cols):
            return _element("pane", vs.source_pane) + _selections_xml(vs, vs.source_pane)
        return _element("pane", _frozen_pane(vs, rows, cols)) + _selection_xml(vs)
    if isinstance(split, Mapping):
        pane = _split_pane(split, vs.source_pane.get("state"))
        if "xSplit" in pane or "ySplit" in pane:
            return _element("pane", pane) + _selections_xml(vs, pane)
    return _selection_xml(vs)


def _element(tag: str, attrs: Mapping[str, str]) -> str:
    return f"<{tag}{''.join(f' {name}={quoteattr(value)}' for name, value in attrs.items())}/>"


def _number(value: Any) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return -1.0


def _still_frozen_as_read(vs: SheetViewState, rows: int, cols: int) -> bool:
    pane = vs.source_pane
    top_left = pane.get("topLeftCell")
    return (
        pane.get("state") in ("frozen", "frozenSplit")
        and (_number(pane.get("ySplit")), _number(pane.get("xSplit"))) == (rows, cols)
        and top_left == vs.pane_top_left_cell
        and (top_left is None or parse_cell(top_left) is not None)
        and pane.get("activePane", "topLeft") in _PANES
    )


def _frozen_pane(vs: SheetViewState, rows: int, cols: int) -> dict[str, str]:
    """``<pane>`` of panes frozen here; its first scrolling cell is outside the frozen ones."""
    pane: dict[str, str] = {}
    if cols > 0:
        pane["xSplit"] = str(cols)
    if rows > 0:
        pane["ySplit"] = str(rows)
    saved = vs.pane_top_left_rc()
    r, c = (max(rows, saved[0]), max(cols, saved[1])) if saved else (rows, cols)
    pane["topLeftCell"] = cell_name(r, c)
    pane["activePane"] = (
        "bottomRight" if (rows > 0 and cols > 0) else ("bottomLeft" if rows > 0 else "topRight")
    )
    pane["state"] = "frozen"
    return pane


def _split_pane(split: Mapping[str, Any], state: str | None) -> dict[str, str]:
    """``<pane>`` of a window split without freezing; the sizes are twentieths of a point."""
    pane: dict[str, str] = {}
    for name, key in (("xSplit", "x_split"), ("ySplit", "y_split")):
        size = _number(split.get(key))
        if 0 < size < float("inf"):
            pane[name] = f"{size:.15g}"
    top_left = split.get("top_left_cell")
    if top_left and parse_cell(str(top_left)) is not None:
        pane["topLeftCell"] = str(top_left)
    if split.get("active_pane") in _PANES:
        pane["activePane"] = str(split["active_pane"])
    if state == "split":
        pane["state"] = state
    return pane


def _current_selection(vs: SheetViewState) -> dict[str, str]:
    ranges = " ".join(p for p in (vs.sqref or "").split() if parse_range(p) is not None)
    if vs.active_cell is None or vs.active_cell_rc() is None:
        # A file may name only the selected ranges; Excel then makes A1 active (#1183).
        return {"sqref": ranges} if ranges else {}
    return {"activeCell": vs.active_cell, "sqref": ranges or vs.active_cell}


def _selection_xml(vs: SheetViewState) -> str:
    current = _current_selection(vs)
    return _element("selection", current) if current else ""


def _selections_xml(vs: SheetViewState, pane: Mapping[str, str]) -> str:
    """The selection of every pane, the active one as it is now."""
    current = _current_selection(vs)
    active_pane = pane.get("activePane", "topLeft")
    kept = [dict(s) for s in vs.source_selections if s.get("pane", "topLeft") in _PANES]
    shown = active_selection(kept, pane.get("activePane"))
    if shown >= 0:
        as_read = kept[shown]
        cell = as_read.get("activeCell")
        if (vs.active_cell, vs.sqref) == (cell, as_read.get("sqref") or cell):
            current = {}  # nothing else was selected since
    if current:
        kept = [s for s in kept if s.get("pane", "topLeft") != active_pane]
        kept.append({"pane": active_pane, **current})
        kept.sort(key=lambda s: _PANES.index(s.get("pane", "topLeft")))
    return "".join(_element("selection", selection) for selection in kept)
