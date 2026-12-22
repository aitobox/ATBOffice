# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""View > Custom Views: named sets of display settings for a workbook (#768).

A custom view remembers, for each sheet, the zoom, the first visible cell, the
selection and frozen panes, and which sheet was active. Excel keeps the names in
``<customWorkbookViews>`` in workbook.xml and each sheet's settings in a
``<customSheetView>`` with the same ``guid`` in the worksheet.

The views live in ``workbook.extra["custom_views"]``; a change sets
``workbook.extra["custom_views_changed"]`` so a save rewrites both parts.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any
from xml.sax.saxutils import quoteattr

from atboffice.modules.spreadsheet.calc.references import cell_name, parse_cell


@dataclass
class SheetCustomView:
    """One sheet's settings in a custom view."""

    zoom: int = 100
    top_left: str | None = None
    active_cell: str | None = None
    sqref: str | None = None
    freeze_rows: int = 0
    freeze_cols: int = 0


@dataclass
class CustomView:
    """A named custom view of the whole workbook."""

    name: str
    guid: str = field(default_factory=lambda: "{" + str(uuid.uuid4()).upper() + "}")
    active_sheet: str | None = None
    sheets: dict[str, SheetCustomView] = field(default_factory=dict)


def custom_views(workbook: Any) -> list[CustomView]:
    """The workbook's custom views, in the order Excel lists them (by name)."""
    views = getattr(workbook, "extra", {}).get("custom_views") or []
    return sorted(views, key=lambda v: v.name.casefold())


def find_view(workbook: Any, name: str) -> CustomView | None:
    key = name.strip().casefold()
    return next((v for v in custom_views(workbook) if v.name.casefold() == key), None)


def set_custom_views(workbook: Any, views: list[CustomView]) -> None:
    """Replace the workbook's custom views and mark them for saving."""
    if views:
        workbook.extra["custom_views"] = list(views)
    else:
        workbook.extra.pop("custom_views", None)
    workbook.extra["custom_views_changed"] = True
    workbook.dirty = True


def blocked_by_tables(workbook: Any) -> bool:
    """Excel offers no custom views in a workbook that holds a table (ListObject)."""
    return any(getattr(sh, "tables", None) for sh in getattr(workbook, "sheets", []))


def sheet_view_from_state(sheet: Any) -> SheetCustomView:
    """A sheet's current saved display settings as a :class:`SheetCustomView`."""
    vs = sheet.view_state
    zoom = sheet.extra.get("zoom") or vs.zoom_scale or 100
    return SheetCustomView(
        zoom=int(zoom),
        top_left=vs.top_left_cell,
        active_cell=vs.active_cell,
        sqref=vs.sqref,
        freeze_rows=int(getattr(sheet, "freeze_rows", 0) or 0),
        freeze_cols=int(getattr(sheet, "freeze_cols", 0) or 0),
    )


# -- SpreadsheetML -----------------------------------------------------------------


def custom_workbook_views_xml(
    workbook: Any, sheet_ids: dict[str, str], window: tuple[int, int] = (1280, 800)
) -> str:
    """``<customWorkbookViews>`` for the views, or "" when there are none.

    ``sheet_ids`` maps a sheet name to its ``sheetId``.
    """
    items = []
    for view in custom_views(workbook):
        sheet_id = sheet_ids.get(view.active_sheet or "") or next(iter(sheet_ids.values()), "1")
        items.append(
            f"<customWorkbookView name={quoteattr(view.name)} guid={quoteattr(view.guid)}"
            f' windowWidth="{window[0]}" windowHeight="{window[1]}"'
            f' activeSheetId="{sheet_id}"/>'
        )
    if not items:
        return ""
    return "<customWorkbookViews>" + "".join(items) + "</customWorkbookViews>"


def custom_sheet_views_xml(workbook: Any, sheet_name: str) -> str:
    """``<customSheetViews>`` of one sheet, or "" when no view covers it."""
    items = []
    for view in custom_views(workbook):
        sv = view.sheets.get(sheet_name)
        if sv is None:
            continue
        attrs = [f"guid={quoteattr(view.guid)}"]
        if sv.zoom and sv.zoom != 100:
            attrs.append(f'scale="{int(sv.zoom)}"')
        if sv.top_left and sv.top_left != "A1":
            attrs.append(f"topLeftCell={quoteattr(sv.top_left)}")
        body = ""
        pane = ""
        if sv.freeze_rows or sv.freeze_cols:
            pane = (
                "bottomRight"
                if sv.freeze_rows and sv.freeze_cols
                else ("bottomLeft" if sv.freeze_rows else "topRight")
            )
            split = ""
            if sv.freeze_cols:
                split += f' xSplit="{int(sv.freeze_cols)}"'
            if sv.freeze_rows:
                split += f' ySplit="{int(sv.freeze_rows)}"'
            tl = cell_name(int(sv.freeze_rows), int(sv.freeze_cols))
            body += f'<pane{split} topLeftCell="{tl}" activePane="{pane}" state="frozen"/>'
        if sv.active_cell:
            pane_attr = f' pane="{pane}"' if pane else ""
            sq = sv.sqref or sv.active_cell
            body += (
                f"<selection{pane_attr} activeCell={quoteattr(sv.active_cell)}"
                f" sqref={quoteattr(sq)}/>"
            )
        items.append(f"<customSheetView {' '.join(attrs)}>{body}</customSheetView>")
    if not items:
        return ""
    return "<customSheetViews>" + "".join(items) + "</customSheetViews>"


def parse_custom_sheet_view(el: Any, attr: Any, find_child: Any) -> tuple[str, SheetCustomView]:
    """Read one ``<customSheetView>`` with the reader's attribute helpers."""
    guid = attr(el, "guid") or ""
    sv = SheetCustomView()
    try:
        sv.zoom = int(float(attr(el, "scale") or 100))
    except ValueError:
        sv.zoom = 100
    sv.top_left = attr(el, "topLeftCell") or None
    pane = find_child(el, "pane")
    if pane is not None and attr(pane, "state") in ("frozen", "frozenSplit"):
        try:
            sv.freeze_cols = max(0, int(float(attr(pane, "xSplit") or 0)))
            sv.freeze_rows = max(0, int(float(attr(pane, "ySplit") or 0)))
        except ValueError:
            sv.freeze_rows = sv.freeze_cols = 0
    sel = find_child(el, "selection")
    if sel is not None:
        sv.active_cell = attr(sel, "activeCell") or None
        sv.sqref = attr(sel, "sqref") or sv.active_cell
    if sv.active_cell and parse_cell(sv.active_cell) is None:
        sv.active_cell = sv.sqref = None
    return guid, sv
