# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Build chart data dictionaries from live worksheet cells.

The Chart Wizard collects a source range plus options; this module turns them into
the ``ChartData`` dictionary that ``ObjectLayerWidget`` renders through
``ChartPainter``, so charts show the user's numbers instead of sample data.
"""

from __future__ import annotations

import logging
from typing import Any

from atboffice.modules.presentation.chart.model import CH_PALETTE
from atboffice.modules.spreadsheet.calc.references import parse_range

logger = logging.getLogger(__name__)

# (wizard type id, wizard subtype id) -> ChartData.kind
_KIND_MAP: dict[str, str] = {
    "column": "col",
    "column/stacked": "colStacked",
    "column/percent_stacked": "colPct",
    "column/3d_clustered": "col",
    "bar": "bar",
    "bar/stacked_bar": "barStacked",
    "bar/percent_stacked_bar": "barPct",
    "line": "line",
    "line/stacked_line": "lineStacked",
    "line/line_markers": "lineMarkers",
    "pie": "pie",
    "pie/pie_exploded": "pie",
    "pie/pie_3d": "pie",
    "scatter": "scatter",
    "scatter/scatter_smooth": "scatter",
    "scatter/scatter_lines": "scatter",
    "area": "area",
    "area/stacked_area": "areaStacked",
    "doughnut": "doughnut",
    "doughnut/doughnut_exploded": "doughnut",
    "radar": "radar",
    "radar/radar_markers": "radarMarkers",
    "radar/radar_filled": "radarFilled",
    # Chart types added in issue 607 (L37)
    "stock": "stock",
    "stock/hlc": "stock",
    "surface": "surface",
    "surface/contour": "surface",
    "bubble": "bubble",
    "bubble/bubble": "bubble",
    "cone": "col",
    "cone/cone_col": "col",
    "cylinder": "col",
    "cylinder/cylinder_col": "col",
    "pyramid": "col",
    "pyramid/pyramid_col": "col",
    "combo": "combo",
    "combo/col_line_secondary": "combo",
}
# Column shape of the cone / cylinder / pyramid types.
_BAR_SHAPES = {"cone": "cone", "cylinder": "cylinder", "pyramid": "pyramid"}

# Subtypes that differ from their kind by a series style or a 3-D view.
_EXPLODED = {"pie_exploded", "doughnut_exploded"}
_VIEW_3D = {
    "3d_clustered": {"rotX": 15, "rotY": 20, "depth": 100, "deep": False},
    "pie_3d": {"rotX": 30, "rotY": 0, "depth": 100},
}

_LEGEND_MAP = {"right": "r", "bottom": "b", "top": "t", "left": "l", "corner": "tr"}
_VALID_CHART_KINDS = frozenset(_KIND_MAP.values())
# Spec keys kept with a chart so it can be refreshed and edited again later.
_SOURCE_KEYS = (
    "type",
    "sub_type",
    "data_range",
    "series_in",
    "custom_series",
    "title",
    "x_axis_title",
    "y_axis_title",
    "show_legend",
    "legend_placement",
    "show_major_x_grid",
    "show_major_y_grid",
    "data_labels",
    "show_data_table",
    "show_legend_keys",
    "show_x_axis",
    "show_y_axis",
)


#: Points of one series that Excel draws at most
MAX_POINTS = 32000


def chart_kind(type_id: str, subtype_id: str = "") -> str:
    """Map a wizard type/subtype pair onto a ``ChartData.kind`` value."""
    if not subtype_id and type_id in _VALID_CHART_KINDS:
        return type_id
    return _KIND_MAP.get(f"{type_id}/{subtype_id}") or _KIND_MAP.get(type_id, "col")


def split_sheet_ref(ref: str) -> tuple[str | None, str]:
    """Split ``=Sheet1!$A$1:$B$4`` / ``'My Sheet'!A1`` into (sheet name, local ref)."""
    text = (ref or "").strip().lstrip("=").strip()
    if "!" not in text:
        return None, text
    sheet, local = text.rsplit("!", 1)
    sheet = sheet.strip()
    if len(sheet) >= 2 and sheet[0] == sheet[-1] == "'":
        sheet = sheet[1:-1].replace("''", "'")
    return sheet or None, local.strip()


def resolve_range(
    ref: str, workbook: Any = None, default_sheet: Any = None
) -> tuple[Any, tuple[int, int, int, int]] | None:
    """Resolve a (possibly sheet-qualified) A1 range to (sheet model, (r1, c1, r2, c2))."""
    sheet_name, local = split_sheet_ref(ref)
    rng = parse_range(local) if local else None
    if rng is None:
        return None
    sheet = default_sheet
    if sheet_name and workbook is not None and hasattr(workbook, "get_sheet_by_name"):
        sheet = workbook.get_sheet_by_name(sheet_name) or default_sheet
    if sheet is None:
        return None
    return sheet, (rng["r1"], rng["c1"], rng["r2"], rng["c2"])


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return float(value)
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.replace(",", "").strip())
        except ValueError:
            return None
    return None


def _point(value: Any) -> float | None:
    """The value a cell gives a chart: None for a blank one, 0 for text, as in Excel."""
    return None if value is None or value == "" else _number(value) or 0.0


def _label(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _category(sheet: Any, row: int, col: int, workbook: Any, axis_code: str = "") -> str:
    """The text of a category cell: a number or date in the format of the axis, if it has one
    of its own, else of the cell, as Excel labels it."""
    from atboffice.modules.presentation.chart.categories import category_text

    value = sheet.get_cell_value(row, col)
    cell = (getattr(sheet, "cells", None) or {}).get((row, col))
    code = axis_code or str(getattr(cell, "format_code", None) or "General")
    if isinstance(value, bool) or not isinstance(value, (int, float)) or code == "General":
        return _label(value)
    date1904 = bool((getattr(workbook, "extra", None) or {}).get("date1904"))
    return category_text(float(value), code, date1904) or _label(value)


def _is_label(value: Any) -> bool:
    return value is not None and value != "" and _number(value) is None


def _clamp_used(sheet: Any, r1: int, c1: int, r2: int, c2: int) -> tuple[int, int, int, int]:
    """Shrink whole-row/whole-column ranges to the populated cells."""
    cells = getattr(sheet, "cells", {}) or {}
    if r2 - r1 > 5000 or c2 - c1 > 500:
        used = [
            (r, c)
            for (r, c), cell in cells.items()
            if r1 <= r <= r2 and c1 <= c <= c2 and getattr(cell, "value", None) is not None
        ]
        if used:
            r2 = min(r2, max(r for r, _ in used))
            c2 = min(c2, max(c for _, c in used))
        else:
            r2, c2 = r1, c1
    return r1, c1, r2, c2


def _clamp_points(sheet: Any, r1: int, c1: int, r2: int, c2: int) -> tuple[int, int, int, int]:
    """The range of one series, no larger than the cells in use and Excel's limit of points."""
    r1, c1, r2, c2 = _clamp_used(sheet, r1, c1, r2, c2)
    c2 = min(c2, c1 + MAX_POINTS - 1)
    return r1, c1, min(r2, r1 + max(1, MAX_POINTS // (c2 - c1 + 1)) - 1), c2


def x_numbers(ref: str, workbook: Any, default_sheet: Any = None) -> list[float] | None:
    """The numbers along the X axis of a scatter series; None when they are not all numbers."""
    found = resolve_range(ref, workbook, default_sheet)
    if found is None:
        return None
    sheet, rect = found
    r1, c1, r2, c2 = _clamp_points(sheet, *rect)
    values = [sheet.get_cell_value(r, c) for r in range(r1, r2 + 1) for c in range(c1, c2 + 1)]
    if values and all(isinstance(v, (int, float)) for v in values):
        return [float(v) for v in values]
    return None


def _table_layout(
    sheet: Any, rect: tuple[int, int, int, int], series_in_rows: bool
) -> tuple[list[list[Any]], bool, bool]:
    """The block as rows of series-major values, and whether it has header row/column."""
    r1, c1, r2, c2 = _clamp_used(sheet, *rect)
    grid = [[sheet.get_cell_value(r, c) for c in range(c1, c2 + 1)] for r in range(r1, r2 + 1)]
    if series_in_rows:
        grid = [list(col) for col in zip(*grid, strict=False)] if grid else []
    if not grid:
        return [], False, False
    n_rows, n_cols = len(grid), len(grid[0])
    header_row = (
        n_rows > 1
        and all(_is_label(v) or v in (None, "") for v in grid[0][1 if n_cols > 1 else 0 :])
        and any(_is_label(v) for v in grid[0])
    )
    header_col = (
        n_cols > 1
        and all(_is_label(row[0]) or row[0] in (None, "") for row in grid[1 if header_row else 0 :])
        and any(_is_label(row[0]) for row in grid[1 if header_row else 0 :])
    )
    return grid, header_row, header_col


def series_refs(cdata: dict[str, Any], workbook: Any, default_sheet: Any) -> dict[str, Any] | None:
    """Sheet-qualified ranges behind a range chart, for the saved chart's ``<c:f>``.

    ``{"cat": ref | None, "series": [{"name": ref | None, "values": ref}, ...]}``;
    None when the chart is not drawn from cell ranges.
    """
    from atboffice.modules.spreadsheet.calc.references import abs_range_name, quote_sheet

    source = cdata.get("source")
    if not isinstance(source, dict):
        return None

    def ref(sheet: Any, r1: int, c1: int, r2: int, c2: int) -> str:
        rg = {"r1": r1, "c1": c1, "r2": r2, "c2": c2}
        return f"{quote_sheet(sheet.name)}!{abs_range_name(rg)}"

    custom = source.get("custom_series") or []
    if custom:
        out_series = []
        cat = None
        for item in custom:
            vals = (item.get("values") or "").lstrip("=")
            if not vals:
                continue
            name = item.get("name") or ""
            out_series.append({"name": name[1:] if name.startswith("=") else None, "values": vals})
            if cat is None and item.get("x_values"):
                cat = str(item["x_values"]).lstrip("=")
        return {"cat": cat, "series": out_series} if out_series else None

    resolved = resolve_range(source.get("data_range", ""), workbook, default_sheet)
    if resolved is None:
        return None
    sheet, rect = resolved
    rows = source.get("series_in") == "rows"
    grid, header_row, header_col = _table_layout(sheet, rect, rows)
    if not grid:
        return None
    r1, c1, r2, c2 = _clamp_used(sheet, *rect)

    # Work in series-major coordinates, then map back to the sheet.
    def cell(i: int, j: int) -> tuple[int, int]:
        return (r1 + j, c1 + i) if rows else (r1 + i, c1 + j)

    n_rows, n_cols = len(grid), len(grid[0])
    first_row = 1 if header_row else 0
    cat = None
    if header_col:
        a, b = cell(first_row, 0), cell(n_rows - 1, 0)
        cat = ref(sheet, a[0], a[1], b[0], b[1])
    out = []
    for j in range(1 if header_col else 0, n_cols):
        a, b = cell(first_row, j), cell(n_rows - 1, j)
        name = None
        if header_row:
            h = cell(0, j)
            name = ref(sheet, h[0], h[1], h[0], h[1])
        out.append({"name": name, "values": ref(sheet, a[0], a[1], b[0], b[1])})
    return {"cat": cat, "series": out}


def table_from_range(
    sheet: Any, rect: tuple[int, int, int, int], series_in_rows: bool = False
) -> tuple[list[str], list[tuple[str, list[float | None]]]]:
    """Read categories and (name, values) series from a rectangular block.

    A first row / first column made of text labels is treated as series names and
    category labels, mirroring how Excel's wizard interprets a selected table.
    """
    grid, header_row, header_col = _table_layout(sheet, rect, series_in_rows)
    if not grid:
        return [], []
    n_cols = len(grid[0])

    data_rows = grid[1:] if header_row else grid
    first_data_col = 1 if header_col else 0

    cats = (
        [_label(row[0]) for row in data_rows]
        if header_col
        else [str(i + 1) for i in range(len(data_rows))]
    )
    series: list[tuple[str, list[float | None]]] = []
    for col in range(first_data_col, n_cols):
        name = _label(grid[0][col]) if header_row else ""
        vals = [_point(row[col]) for row in data_rows]
        series.append((name, vals))
    return cats, series


def build_chart_data(
    spec: dict[str, Any],
    workbook: Any = None,
    default_sheet: Any = None,
    axis_code: str = "",
) -> dict[str, Any]:
    """Build a ``ChartData`` dictionary for a Chart Wizard ``get_chart_spec()`` result.

    ``axis_code`` is the number format an existing chart's category axis sets itself.
    """
    cats: list[str] = []
    series: list[tuple[str, list[float | None]]] = []
    custom = spec.get("custom_series") or []
    if custom:
        for idx, item in enumerate(custom):
            vals_ref = resolve_range(item.get("values", ""), workbook, default_sheet)
            if vals_ref is None:
                continue
            sh, rect = vals_ref
            r1, c1, r2, c2 = _clamp_points(sh, *rect)
            vals = [
                _point(sh.get_cell_value(r, c))
                for r in range(r1, r2 + 1)
                for c in range(c1, c2 + 1)
            ]
            name = _series_name(item.get("name", ""), workbook, default_sheet) or f"系列{idx + 1}"
            series.append((name, vals))
            if not cats:
                x_ref = resolve_range(item.get("x_values", ""), workbook, default_sheet)
                if x_ref is not None:
                    xs, x_rect = x_ref
                    xr1, xc1, xr2, xc2 = _clamp_points(xs, *x_rect)
                    cats = [
                        _category(xs, r, c, workbook, axis_code)
                        for r in range(xr1, xr2 + 1)
                        for c in range(xc1, xc2 + 1)
                    ]
        if series and not cats:
            cats = [str(i + 1) for i in range(max(len(v) for _, v in series))]
    else:
        resolved = resolve_range(spec.get("data_range", ""), workbook, default_sheet)
        if resolved is not None:
            sh, rect = resolved
            cats, series = table_from_range(sh, rect, spec.get("series_in") == "rows")

    sub = str(spec.get("sub_type", ""))
    kind = chart_kind(str(spec.get("type", "column")), sub)
    legend = _LEGEND_MAP.get(str(spec.get("legend_placement", "right")), "r")
    if not spec.get("show_legend", True):
        legend = "none"
    labels = str(spec.get("data_labels", "none") or "none")
    data: dict[str, Any] = {
        "v": 2,
        "kind": kind,
        "title": spec.get("title", "") or "",
        "legend": legend,
        "gridY": bool(spec.get("show_major_y_grid", True)),
        "labels": labels != "none",
        "cats": cats,
        "series": [
            {"name": name or f"系列{i + 1}", "vals": vals, "color": CH_PALETTE[i % len(CH_PALETTE)]}
            for i, (name, vals) in enumerate(series)
        ],
        "fsz": 10.0,
        "ax": {"c": {"tick": "out", "rev": False}, "v": {}},
        "source": {k: spec[k] for k in _SOURCE_KEYS if k in spec},
    }
    if labels != "none":
        data["lblKind"] = labels  # "series" / "category" / "value" / "percent"
    if spec.get("show_data_table"):
        data["dataTable"] = True
        if spec.get("show_legend_keys"):
            data["dataTableKeys"] = True
    if sub in _VIEW_3D:
        data["view3D"] = dict(_VIEW_3D[sub])
    shape = _BAR_SHAPES.get(str(spec.get("type", "")))
    if shape:
        data["barShape"] = shape
        data["view3D"] = {"rotX": 15, "rotY": 20, "depth": 100, "deep": False}
    if kind == "combo" and len(data["series"]) > 1:
        data["series"][-1]["secondary"] = True  # the last series on the secondary axis
    for ser in data["series"]:
        if sub in _EXPLODED:
            ser["expl"] = 25
        if sub == "scatter_smooth":
            ser["smooth"] = True
            ser["line"] = {"type": "solid"}
        elif sub == "scatter_lines":
            ser["line"] = {"type": "solid"}
    if spec.get("show_major_y_grid", True):
        data["ax"]["v"]["grid"] = {"c": "#D9D9D9", "w": 0.75}
    if spec.get("show_major_x_grid"):
        data["ax"]["c"]["grid"] = {"c": "#D9D9D9", "w": 0.75}
    if spec.get("show_x_axis") is False:
        data["ax"]["c"]["delete"] = True
    if spec.get("show_y_axis") is False:
        data["ax"]["v"]["delete"] = True
    # Axis titles are kept with the chart so a later editor/writer can show them.
    if spec.get("x_axis_title"):
        data["ax"]["c"]["title"] = spec["x_axis_title"]
    if spec.get("y_axis_title"):
        data["ax"]["v"]["title"] = spec["y_axis_title"]
    return data


def source_from_chart_xml(chart_xml: bytes, kind: str) -> dict[str, Any] | None:
    """Rebuild a chart's ``source`` from the ``<c:f>`` ranges in a saved chart part."""
    from lxml import etree

    from atboffice.modules.presentation.chart.combo_xml import modelled_groups
    from atboffice.vfs.strict_ooxml import part_to_transitional

    ns = {"c": "http://schemas.openxmlformats.org/drawingml/2006/chart"}
    try:
        root = etree.fromstring(part_to_transitional(chart_xml))
    except etree.XMLSyntaxError:
        return None
    series = []
    # Only the series the model holds: another one would be added to the chart by the next
    # refresh, and the save would then replace the chart of the file (#1082).
    plot = root.find(".//c:plotArea", ns)
    groups = modelled_groups(plot) if plot is not None else []
    for ser in (el for group in groups for el in group.iterfind("c:ser", ns)):
        vals = ser.findtext("c:val/c:numRef/c:f", namespaces=ns) or ser.findtext(
            "c:yVal/c:numRef/c:f", namespaces=ns
        )
        if not vals:
            return None  # literal data: nothing to follow
        name_f = ser.findtext("c:tx/c:strRef/c:f", namespaces=ns)
        name = "=" + name_f if name_f else (ser.findtext("c:tx/c:v", namespaces=ns) or "")
        cat = (
            ser.findtext("c:cat/c:strRef/c:f", namespaces=ns)
            or ser.findtext("c:cat/c:numRef/c:f", namespaces=ns)
            or ser.findtext("c:xVal/c:numRef/c:f", namespaces=ns)
            or ser.findtext("c:xVal/c:strRef/c:f", namespaces=ns)
        )
        series.append({"name": name, "values": "=" + vals, "x_values": "=" + cat if cat else ""})
    if not series:
        return None
    wizard = next((k for k, v in _KIND_MAP.items() if v == kind), "column")
    type_id, _, sub = wizard.partition("/")
    return {"type": type_id, "sub_type": sub, "custom_series": series}


def refresh_chart_data(cdata: dict[str, Any], workbook: Any, default_sheet: Any) -> bool:
    """Re-read a range chart's numbers from its source cells; True when they changed.

    Colours, kind and other formatting the person set later are kept; only the
    categories, series names and values are replaced.
    """
    from atboffice.modules.presentation.chart.categories import axis_format

    source = cdata.get("source")
    if not isinstance(source, dict) or cdata.get("pivot_id"):
        return False
    fresh = build_chart_data(source, workbook, default_sheet, axis_format(cdata.get("ax")))
    if not fresh["series"]:
        return False
    old = cdata.get("series") or []
    items = [
        item
        for item in source.get("custom_series") or []
        if resolve_range(item.get("values", ""), workbook, default_sheet) is not None
    ]
    refs = [str(item.get("x_values") or "") for item in items]
    new_series = []
    for i, ser in enumerate(fresh["series"]):
        merged = dict(old[i]) if i < len(old) else dict(ser)
        if i >= len(old) or i >= len(items) or str(items[i].get("name") or "").strip():
            merged["name"] = ser["name"]  # a series without a name keeps the one it shows
        merged["vals"] = ser["vals"]
        if "xs" in merged and i < len(refs):
            xs = x_numbers(refs[i], workbook, default_sheet)
            if xs is not None:
                merged["xs"] = xs
        new_series.append(merged)
    if cdata.get("cats") == fresh["cats"] and old == new_series:
        return False
    if cdata.get("cats") != fresh["cats"]:
        _follow_dates(cdata, fresh["cats"], next(filter(None, refs), ""), workbook, default_sheet)
    cdata["cats"] = fresh["cats"]
    cdata["series"] = new_series
    return True


def _follow_dates(
    cdata: dict[str, Any], cats: list[str], ref: str, workbook: Any, default_sheet: Any
) -> None:
    """Take the dates of a date axis from its cells too; text there ends the date axis."""
    axis = (cdata.get("ax") or {}).get("c") or {}
    found = resolve_range(ref, workbook, default_sheet) if axis.get("date") else None
    if found is None or not isinstance(axis.get("num"), dict):
        return
    sheet, rect = found
    r1, c1, r2, c2 = _clamp_points(sheet, *rect)
    cells = [sheet.get_cell_value(r, c) for r in range(r1, r2 + 1) for c in range(c1, c2 + 1)]
    if len(cells) != len(cats) or any(_is_label(v) for v in cells):
        return
    dates = ["" if v is None or v == "" else f"{_number(v):.15g}" for v in cells]
    num = {**axis["num"], "cats": list(cats), "vals": dates}
    cdata["ax"] = {**cdata["ax"], "c": {**axis, "num": num}}


def with_cell_formats(chart: Any, source: Any, workbook: Any, default_sheet: Any) -> Any:
    """``chart`` (a ``ChartData``) with data labels in the format its cells have now.

    A file keeps a copy of that format, which Excel renews on opening. The chart is changed
    for painting only, so a chart nobody edited is saved as it was.
    """
    items = source.get("custom_series") or [] if isinstance(source, dict) else []
    if len(items) != len(chart.series):
        return chart
    for item, series in zip(items, chart.series, strict=True):
        if not series.lbl or series.lbl.get("fmtOwn"):
            continue
        found = resolve_range(str(item.get("values") or ""), workbook, default_sheet)
        if found is None:
            continue  # a defined name or another workbook: the copy is all there is
        sheet, (r, c, _, _) = found
        cell = sheet.get_cell(r, c)
        code = cell.format_code if cell is not None else ""
        series.lbl = {k: v for k, v in series.lbl.items() if k != "fmt"}
        if code and code != "General":
            series.lbl["fmt"] = code
    return chart


def sync_range_charts(workbook: Any) -> int:
    """Refresh every range-linked chart in ``workbook`` after its cells changed."""
    updated = 0
    for sheet in getattr(workbook, "sheets", None) or []:
        for obj in getattr(sheet, "drawings", None) or []:
            cdata = getattr(obj, "chart_data", None)
            if getattr(obj, "kind", None) == "chart" and isinstance(cdata, dict):
                try:
                    if refresh_chart_data(cdata, workbook, sheet):
                        updated += 1
                except Exception:
                    logger.exception("Chart %s could not be refreshed", getattr(obj, "name", ""))
    return updated


def _series_name(ref: str, workbook: Any, default_sheet: Any) -> str:
    text = (ref or "").strip()
    if not text.startswith("="):
        return text
    resolved = resolve_range(text, workbook, default_sheet)
    if resolved is None:
        return text.lstrip("=")
    sh, (r1, c1, _, _) = resolved
    return _label(sh.get_cell_value(r1, c1))


def build_pivot_chart_data(
    workbook: Any,
    report: Any,
    chart_type: str = "column",
) -> dict[str, Any]:
    """Build a ``ChartData`` dictionary from a rendered ``PivotReport`` summary."""
    sheet_name = getattr(report, "sheet_name", None) or getattr(report, "dest_sheet", None) or ""
    dst_sheet = (
        workbook.get_sheet_by_name(sheet_name)
        if (workbook is not None and sheet_name and hasattr(workbook, "get_sheet_by_name"))
        else None
    )
    bbox = getattr(report, "bbox", None)
    if bbox is None:
        dr = int(getattr(report, "dest_r", 0))
        dc = int(getattr(report, "dest_c", 0))
        bbox = (dr, dc, dr, dc)
    r0, c0, r2, c2 = bbox

    layout = getattr(report, "layout", None)
    meta = getattr(report, "meta", None)
    n_row_cols = max(1, len(layout.rows)) if layout is not None else 1
    n_col_fields = len(layout.columns) if layout is not None else 0
    n_vals = len(layout.values) if layout is not None else 0

    filter_rows = set(getattr(meta, "filter_rows", ()) or ())
    header_rows = sorted(getattr(meta, "header_rows", ()) or ())
    subtotal_rows = set(getattr(meta, "subtotal_rows", ()) or ())
    grand_total_rows = set(getattr(meta, "grand_total_rows", ()) or ())
    grand_total_cols = set(getattr(meta, "grand_total_cols", ()) or ())

    cats: list[str] = []
    series: list[tuple[str, list[float]]] = []

    if dst_sheet is not None:
        data_rows = [
            r
            for r in (getattr(meta, "data_rows", None) or [])
            if r not in subtotal_rows and r not in grand_total_rows
        ]
        if not data_rows:
            skip_rows = filter_rows | set(header_rows) | subtotal_rows | grand_total_rows
            for r in range(r0, r2 + 1):
                if r in skip_rows:
                    continue
                row_vals = [
                    _label(dst_sheet.get_cell_value(r, c0 + k)).strip() for k in range(n_row_cols)
                ]
                if not any(row_vals):
                    continue
                if row_vals[0].lower() in ("grand total", "总计"):
                    continue
                data_rows.append(r)
        if not data_rows and grand_total_rows:
            data_rows = sorted(grand_total_rows)

        last_labels = [""] * n_row_cols
        for idx, r in enumerate(data_rows):
            for lvl in range(n_row_cols):
                txt = _label(dst_sheet.get_cell_value(r, c0 + lvl)).strip()
                if txt:
                    last_labels[lvl] = txt
                    for k in range(lvl + 1, n_row_cols):
                        last_labels[k] = ""
            cat = " / ".join(p for p in last_labels if p)
            cats.append(cat or str(idx + 1))

        data_c_start = c0 + n_row_cols
        val_cols = [c for c in range(data_c_start, c2 + 1) if c not in grand_total_cols]
        if not val_cols and data_c_start <= c2:
            val_cols = list(range(data_c_start, c2 + 1))

        name_rows = header_rows[1:] if (len(header_rows) > 1 and n_col_fields > 0) else header_rows
        if len(val_cols) > 1 and name_rows:
            leaf_r = name_rows[-1]
            filtered_cols = [
                c
                for c in val_cols
                if _label(dst_sheet.get_cell_value(leaf_r, c)).strip().lower() != "grand total"
            ]
            if filtered_cols:
                val_cols = filtered_cols

        last_hdrs = [""] * max(0, len(name_rows) - 1)
        for idx, col_c in enumerate(val_cols):
            name_parts: list[str] = []
            for h_idx, hr in enumerate(name_rows):
                txt = _label(dst_sheet.get_cell_value(hr, col_c)).strip()
                if h_idx < len(last_hdrs):
                    if txt:
                        last_hdrs[h_idx] = txt
                    elif last_hdrs[h_idx]:
                        txt = last_hdrs[h_idx]
                if txt:
                    name_parts.append(txt)
            sname = " / ".join(name_parts)
            if (
                sname in ("", "Total")
                and len(val_cols) == 1
                and n_col_fields == 0
                and n_vals == 1
                and layout is not None
            ):
                sname = layout.values[0].display_label
            vals = [_number(dst_sheet.get_cell_value(r, col_c)) or 0.0 for r in data_rows]
            series.append((sname or f"系列{idx + 1}", vals))

    kind = chart_kind(str(chart_type or "column"))
    title = getattr(report, "name", "") or sheet_name or "PivotChart"
    pivot_id = getattr(report, "id", None) or getattr(report, "name", "")
    return {
        "v": 2,
        "kind": kind,
        "title": title,
        "legend": "r",
        "gridY": True,
        "labels": False,
        "cats": cats,
        "series": [
            {"name": name or f"系列{i + 1}", "vals": vals, "color": CH_PALETTE[i % len(CH_PALETTE)]}
            for i, (name, vals) in enumerate(series)
        ],
        "fsz": 10.0,
        "ax": {
            "c": {"tick": "out", "rev": False},
            "v": {"grid": {"c": "#D9D9D9", "w": 0.75}},
        },
        "pivot_id": pivot_id,
    }


def sync_pivot_charts(workbook: Any, report: Any) -> int:
    """Update all chart FloatingObjects linked to ``report`` via ``pivot_id``."""
    if workbook is None or report is None:
        return 0
    report_id = getattr(report, "id", None)
    if not report_id:
        return 0
    updated = 0
    for sheet in getattr(workbook, "sheets", []) or []:
        for obj in getattr(sheet, "drawings", []) or []:
            if getattr(obj, "kind", None) != "chart":
                continue
            cdata = getattr(obj, "chart_data", None)
            if not isinstance(cdata, dict) or cdata.get("pivot_id") != report_id:
                continue
            cur_kind = str(cdata.get("kind") or "col")
            fresh = build_pivot_chart_data(workbook, report, chart_type=cur_kind)
            merged = dict(cdata)
            merged["cats"] = fresh["cats"]
            merged["series"] = fresh["series"]
            merged["pivot_id"] = report_id
            obj.chart_data = merged
            sheet.dirty = True
            updated += 1
    return updated
