# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""DrawingML Chart XML serialization (<c:chartSpace>) and embedded workbook generation."""

from __future__ import annotations

import html
import io
import logging
import math
import zipfile
from collections.abc import Sequence
from dataclasses import replace
from typing import Any

from atboffice.core.i18n import safe_tr
from atboffice.drawing.dml import (
    SCHEME_ALIASES,
    first_color,
    parse_fill_element,
    resolve_color,
    theme_map,
)
from atboffice.drawing.dml_painter import DASH_PATTERNS
from atboffice.modules.presentation.chart.analysis_xml import (
    analysis_xml,
    parse_error_bars,
    parse_trend,
    walls_xml,
)
from atboffice.modules.presentation.chart.axis_xml import (
    STACKED,
    axis_bounds_xml,
    axis_title_xml,
    x_axis_xml,
)
from atboffice.modules.presentation.chart.blanks import MODES, read_mode, read_values
from atboffice.modules.presentation.chart.box_layout import layout_xml, overlay_xml, read_layout
from atboffice.modules.presentation.chart.box_shadow import read_shadow, shadow_xml
from atboffice.modules.presentation.chart.categories import (
    axis_format,
    number_source,
    point_texts,
    read_categories,
)
from atboffice.modules.presentation.chart.combo_xml import (
    combo_plot_xml,
    group_kind,
    line_props_xml,
    modelled_groups,
    plain_line_group,
    secondary_groups,
    secondary_value_axis,
    stored_plot,
)
from atboffice.modules.presentation.chart.date_axis import UNITS, read_date_axis
from atboffice.modules.presentation.chart.model import (
    CH_PALETTE,
    ChartData,
    SeriesData,
    safe_size,
)
from atboffice.modules.presentation.chart.picture_fill import (
    PictureOf,
    is_picture,
    picture_fill_xml,
    read_picture_fill,
)
from atboffice.modules.presentation.chart.point_format import (
    labels_xml,
    lift_common_labels,
    parse_labels,
    parse_point_colors,
    point_colors_xml,
)
from atboffice.modules.presentation.chart.series_lines import parse_series_lines, series_lines_xml
from atboffice.modules.presentation.chart.title_effects import parse_title_effects, title_run_xml
from atboffice.modules.presentation.chart.user_shapes import PartOf, read_user_shapes
from atboffice.modules.presentation.chart.value_format import (
    read_value_format,
    source_format,
    value_format_xml,
)
from atboffice.modules.presentation.io.xml_utils import NS_A, NS_R, XML_DECL
from atboffice.vfs import etree as ET
from atboffice.vfs.strict_ooxml import STRICT_PREFIX, part_to_transitional

logger = logging.getLogger(__name__)

NS_C = "http://schemas.openxmlformats.org/drawingml/2006/chart"
WORKSHEET_CHART_FILL = "#FFFFFF"
WORKSHEET_CHART_BORDER = "#868686"


def _spec_color_xml(color: Any, alpha: float = 1.0) -> str:
    """``a:srgbClr`` of a chart colour: ``#RRGGBB`` or a theme slot name."""
    text = str(color or "")
    if not text.startswith("#"):
        text = theme_map(None).get(text, "#FFFFFF")
    child = f'<a:alpha val="{round(alpha * 100000)}"/>' if alpha < 1.0 else ""
    return f'<a:srgbClr val="{html.escape(text.lstrip("#")[:6].upper())}">{child}</a:srgbClr>'


def _spec_fill_xml(spec: dict[str, Any] | None) -> str:
    """DrawingML fill of a chart background spec (see :func:`_parse_sp_fill_spec`)."""
    if not spec:
        return ""
    if spec.get("t") == "none":
        return "<a:noFill/>"
    if spec.get("t") == "grad" and spec.get("stops"):
        stops = "".join(
            f'<a:gs pos="{round(float(stop[0]) * 100000)}">'
            f"{_spec_color_xml(stop[1], float(stop[2]) if len(stop) > 2 else 1.0)}</a:gs>"
            for stop in spec["stops"]
        )
        path = str(spec.get("path") or "lin")
        if path in ("circle", "rect", "shape"):
            left, top, right, bottom = (
                round(float(v) * 100000) for v in spec.get("fill_to_rect") or (0.5, 0.5, 0.5, 0.5)
            )
            shape = (
                f'<a:path path="{path}"><a:fillToRect l="{left}" t="{top}" r="{right}" '
                f'b="{bottom}"/></a:path>'
            )
        else:
            shape = f'<a:lin ang="{round(float(spec.get("ang", 90.0)) % 360 * 60000)}" scaled="0"/>'
        return f"<a:gradFill><a:gsLst>{stops}</a:gsLst>{shape}</a:gradFill>"
    alpha = spec.get("a")
    fill = _spec_color_xml(spec.get("c"), float(alpha) if alpha is not None else 1.0)
    return f"<a:solidFill>{fill}</a:solidFill>"


def _box_props_xml(
    bg: dict[str, Any] | None, border: dict[str, Any] | None, shadow: dict[str, Any] | None
) -> str:
    """``c:spPr`` with the fill, outline and shadow of a title or legend; empty without any."""
    line = _area_line_xml(border) if border else ""
    fill = _spec_fill_xml(bg)
    effects = shadow_xml(shadow)
    return f"<c:spPr>{fill}{line}{effects}</c:spPr>" if fill or line or effects else ""


def _plot_layout_xml(c: ChartData) -> str:
    """``c:layout`` of a pie or doughnut, whose place matters to the shapes drawn on it."""
    place = (c.user_shapes or {}).get("plot")
    if not place:
        return "<c:layout/>"
    sizes = "".join(
        f'<c:{name} val="{float(v):.15g}"/>' for name, v in zip("xywh", place, strict=True)
    )
    return (
        '<c:layout><c:manualLayout><c:layoutTarget val="inner"/><c:xMode val="edge"/>'
        f'<c:yMode val="edge"/>{sizes}</c:manualLayout></c:layout>'
    )


def _legend_text_xml(ax: dict[str, Any]) -> str:
    """``c:txPr`` with the size and colour the legend states for its text (#1234)."""
    size, color = safe_size(ax.get("legendSize")), ax.get("legendColor")
    if size is None and not color:
        return ""
    sz = f' sz="{round(size * 100)}"' if size is not None else ""
    fill = ""
    if color:
        name = str(color)
        color_xml = _spec_color_xml(name) if name[:1] == "#" else f'<a:schemeClr val="{name}"/>'
        fill = f"<a:solidFill>{color_xml}</a:solidFill>"
    return (
        f"<c:txPr><a:bodyPr/><a:lstStyle/><a:p><a:pPr><a:defRPr{sz}>{fill}</a:defRPr></a:pPr>"
        '<a:endParaRPr lang="en-US"/></a:p></c:txPr>'
    )


def _line_width_xml(border: dict[str, Any]) -> str:
    """The ``w`` attribute of an ``a:ln``, where the outline states its width."""
    return f' w="{round(float(border["w"]) * 12700)}"' if border.get("w") else ""


def _dash_xml(border: dict[str, Any]) -> str:
    dash = str(border.get("dash") or "solid")
    return f'<a:prstDash val="{dash}"/>' if dash != "solid" and dash in DASH_PATTERNS else ""


def _area_line_xml(border: dict[str, Any]) -> str:
    """The ``a:ln`` around the chart area or the plot area."""
    dash = _dash_xml(border)
    return f"<a:ln{_line_width_xml(border)}>{_spec_fill_xml(border)}{dash}</a:ln>"


def _chart_space_props_xml(c: ChartData, picture_rid: str = "") -> str:
    """The chart area's fill and border (``c:spPr``) and the size of all text (``c:txPr``).

    ``picture_rid`` names the picture behind the chart; without it that is left out.
    """
    if c.bg and is_picture(c.bg):
        fill = picture_fill_xml(c.bg, picture_rid) if picture_rid else ""
    else:
        fill = _spec_fill_xml(c.bg)
    line = ""
    if c.border:
        # A chart that names its border and no fill has none.
        fill = fill or "<a:noFill/>"
        line = _area_line_xml(c.border)
    effects = shadow_xml(c.shadow)
    sp_pr = f"<c:spPr>{fill}{line}{effects}</c:spPr>" if fill or line or effects else ""
    if not c.fsz_own:
        return sp_pr
    return (
        f"{sp_pr}<c:txPr><a:bodyPr/><a:lstStyle/><a:p><a:pPr>"
        f'<a:defRPr sz="{int(round(c.fsz * 100))}"/></a:pPr><a:endParaRPr lang="en-US"/></a:p>'
        "</c:txPr>"
    )


def _marker_xml(s: SeriesData) -> str:
    """``c:marker`` of a series that names its own symbol."""
    symbol = str((s.marker or {}).get("sym") or "")
    if not symbol:
        return ""
    size = safe_size((s.marker or {}).get("size"))
    size_xml = f'<c:size val="{max(2, min(72, round(size)))}"/>' if size else ""
    return f'<c:marker><c:symbol val="{html.escape(symbol)}"/>{size_xml}</c:marker>'


def chart_to_xml(
    chart: ChartData | dict[str, Any],
    refs: dict[str, Any] | None = None,
    *,
    picture_rid: str = "",
    user_shapes_rid: str = "",
) -> str:
    """Serialize ChartData or dict into OpenXML DrawingML <c:chartSpace>.

    ``refs`` (``{"cat": f, "series": [{"name": f, "values": f}]}``) links the
    series to worksheet ranges: they are written as ``<c:f>`` with the current
    values as the cache, so Excel and our reader keep the chart live. ``picture_rid`` is the
    relationship to the picture behind the chart, when it has one, and ``user_shapes_rid``
    that to the shapes drawn on it.
    """
    if isinstance(chart, dict):
        chart_obj = ChartData.from_dict(chart)
    else:
        chart_obj = chart

    c = chart_obj
    kind = c.kind
    cats = c.cats or ["1st Qtr", "2nd Qtr", "3rd Qtr", "4th Qtr"]
    series = c.series or []

    # Title XML
    title_xml = ""
    if c.title:
        title_sz = int(round(c.title_size() * 100))
        title_b = int(bool(c.title_tx.get("b", True)))
        title_format = title_run_xml(c.title_tx)
        title_lines = c.title.split("\n")
        para_xmls = []
        for line in title_lines:
            escaped = html.escape(line)
            para_xmls.append(
                f'<a:p><a:pPr><a:defRPr sz="{title_sz}" b="{title_b}"/></a:pPr>'
                f'<a:r><a:rPr lang="en-US" sz="{title_sz}" b="{title_b}">{title_format}</a:rPr>'
                f"<a:t>{escaped}</a:t></a:r></a:p>"
            )
        title_xml = (
            f"<c:title><c:tx><c:rich><a:bodyPr/><a:lstStyle/>"
            f"{''.join(para_xmls)}</c:rich></c:tx>"
            f"{layout_xml(c.title_layout)}{overlay_xml(c.title_layout)}"
            f"{_box_props_xml(c.title_bg, c.title_border, c.title_shadow)}</c:title>"
            f'<c:autoTitleDeleted val="0"/>'
        )
    else:
        title_xml = '<c:autoTitleDeleted val="1"/>'

    # Legend XML
    legend_xml = ""
    if c.legend and c.legend != "none":
        legend_xml = (
            f'<c:legend><c:legendPos val="{c.legend}"/>'
            f"{layout_xml(c.legend_layout)}{overlay_xml(c.legend_layout)}"
            f"{_box_props_xml(c.legend_bg, c.legend_border, c.legend_shadow)}"
            f"{_legend_text_xml(c.ax)}</c:legend>"
        )

    # Categories XML for a series
    refs = refs or {}
    ref_series = refs.get("series") or []

    numbers = number_source(c.ax, cats)
    epoch = int(
        bool(numbers and numbers.get("date1904"))
        or any(isinstance(look, dict) and look.get("date1904") for look in c.ax.values())
    )

    def cat_xml() -> str:
        if numbers is not None:  # dates and numbers stay what they are, in their format
            points = "".join(
                f'<c:pt idx="{i}"><c:v>{html.escape(v)}</c:v></c:pt>'
                for i, v in enumerate(numbers["vals"])
                if v != ""
            )
            data = (
                f"<c:formatCode>{html.escape(numbers['code'])}</c:formatCode>"
                f'<c:ptCount val="{len(cats)}"/>{points}'
            )
            if refs.get("cat"):
                return (
                    f"<c:cat><c:numRef><c:f>{html.escape(refs['cat'])}</c:f>"
                    f"<c:numCache>{data}</c:numCache></c:numRef></c:cat>"
                )
            return f"<c:cat><c:numLit>{data}</c:numLit></c:cat>"
        pt_xmls = "".join(
            f'<c:pt idx="{i}"><c:v>{html.escape(cat)}</c:v></c:pt>' for i, cat in enumerate(cats)
        )
        if refs.get("cat"):
            return (
                f"<c:cat><c:strRef><c:f>{html.escape(refs['cat'])}</c:f><c:strCache>"
                f'<c:ptCount val="{len(cats)}"/>{pt_xmls}</c:strCache></c:strRef></c:cat>'
            )
        return f'<c:cat><c:strLit><c:ptCount val="{len(cats)}"/>{pt_xmls}</c:strLit></c:cat>'

    def code_xml(axis: str) -> str:
        code = source_format(c.ax.get(axis)) or "General"
        return f"<c:formatCode>{html.escape(code)}</c:formatCode>"

    def points_xml(vals: list[float]) -> str:
        return "".join(
            f'<c:pt idx="{i}"><c:v>{v}</c:v></c:pt>'
            for i, v in enumerate(vals)
            if not math.isnan(v)
        )

    def val_ref_xml(vals: list[float], f: str, axis: str) -> str:
        pt_xmls = points_xml(vals)
        return (
            f"<c:val><c:numRef><c:f>{html.escape(f)}</c:f><c:numCache>{code_xml(axis)}"
            f'<c:ptCount val="{len(vals)}"/>{pt_xmls}</c:numCache></c:numRef></c:val>'
        )

    # Values XML for a series
    def val_xml(vals: list[float], axis: str, tag: str = "c:val") -> str:
        pt_xmls = points_xml(vals)
        return (
            f"<{tag}><c:numLit>{code_xml(axis)}"
            f'<c:ptCount val="{len(vals)}"/>{pt_xmls}</c:numLit></{tag}>'
        )

    # Series XML list
    ser_xmls: list[str] = []
    for i, s in enumerate(series):
        s_name = html.escape(s.name or f"Series {i + 1}")
        s_ref = ref_series[i] if i < len(ref_series) else {}
        if s_ref.get("name"):
            tx_xml = (
                f"<c:tx><c:strRef><c:f>{html.escape(s_ref['name'])}</c:f><c:strCache>"
                f'<c:ptCount val="1"/><c:pt idx="0"><c:v>{s_name}</c:v></c:pt>'
                f"</c:strCache></c:strRef></c:tx>"
            )
        else:
            tx_xml = f"<c:tx><c:v>{s_name}</c:v></c:tx>"
        sp_pr = ""
        if s.color:
            hex_c = s.color.lstrip("#")
            clr = f'<a:srgbClr val="{hex_c}"/>'
            if s.plot_kind().startswith("area") if kind == "combo" else kind.startswith("area"):
                clr = _spec_color_xml(s.color, s.fill_alpha())
            sp_pr = f"<c:spPr><a:solidFill>{clr}</a:solidFill></c:spPr>"
        if (s.plot_kind() if kind == "combo" else kind).startswith(("col", "bar")):
            if border := _series_border_xml(s.border):
                sp_pr = f"{sp_pr.removesuffix('</c:spPr>') or '<c:spPr>'}{border}</c:spPr>"

        if kind in ("pie", "doughnut") and s.expl:
            sp_pr += f'<c:explosion val="{round(s.expl)}"/>'
        points = "" if kind == "surface" else point_colors_xml(s.point_colors) + labels_xml(c, s)
        points += analysis_xml(replace(c, kind=s.plot_kind()) if kind == "combo" else c, s)
        if kind in ("scatter", "bubble"):
            xs = s.xs or [float(k + 1) for k in range(len(s.vals))]
            x_xml = val_xml(xs, "c", tag="c:xVal")
            y_xml = val_xml(s.vals, "v", tag="c:yVal")
            bubble_sz = (
                val_xml(s.sizes or s.vals, "", tag="c:bubbleSize") if kind == "bubble" else ""
            )
            if kind == "scatter":
                # Points only, straight lines or smoothed lines stay distinct (issue 607).
                has_line = bool(s.line) and (s.line or {}).get("type") != "none"
                ln = "" if has_line else "<a:ln><a:noFill/></a:ln>"
                fill = sp_pr[len("<c:spPr>") : -len("</c:spPr>")] if sp_pr else ""
                sp_pr = f"<c:spPr>{fill}{ln}</c:spPr>" if (fill or ln) else ""
                smooth = f'<c:smooth val="{1 if s.smooth else 0}"/>'
                ser_body = f"{tx_xml}{sp_pr}{_marker_xml(s)}{points}{x_xml}{y_xml}{smooth}"
            else:
                ball = '<c:bubble3D val="1"/>' if s.bubble3d else ""
                ser_body = f"{tx_xml}{sp_pr}{points}{x_xml}{y_xml}{bubble_sz}{ball}"
        else:
            if kind == "combo" and s.plot_kind() == "line":
                sp_pr = line_props_xml(s) + _marker_xml(s)
            axis = "v2" if kind == "combo" and s.secondary else "v"
            vals_xml = (
                val_ref_xml(s.vals, s_ref["values"], axis)
                if s_ref.get("values")
                else val_xml(s.vals, axis)
            )
            ser_body = f"{tx_xml}{sp_pr}{points}{cat_xml()}{vals_xml}"

        ser_xmls.append(f'<c:ser><c:idx val="{i}"/><c:order val="{i}"/>{ser_body}</c:ser>')

    all_ser = "".join(ser_xmls)
    ax1 = 50010001
    ax2 = 50010002
    ax_ids = f'<c:axId val="{ax1}"/><c:axId val="{ax2}"/>'

    cat_orient = "maxMin" if (c.ax.get("c") or {}).get("rev") else "minMax"
    cat_del = int(bool((c.ax.get("c") or {}).get("delete")))
    val_del = int(bool((c.ax.get("v") or {}).get("delete")))
    is_bar = kind in ("bar", "barStacked", "barPct")
    own_format = axis_format(c.ax) if number_source(c.ax, cats) else ""
    cat_format = (
        f'<c:numFmt formatCode="{html.escape(own_format)}" sourceLinked="0"/>' if own_format else ""
    )
    skip = (c.ax.get("c") or {}).get("tick_lbl_skip")
    lbl_skip = f'<c:tickLblSkip val="{int(skip)}"/>' if skip else ""
    turn = next((k for k, v in _LABEL_TURNS.items() if v == (c.ax.get("c") or {}).get("rot")), "")
    lbl_turn = (
        f'<c:txPr><a:bodyPr rot="{turn}" vert="horz"/><a:lstStyle/><a:p><a:pPr><a:defRPr/></a:pPr>'
        '<a:endParaRPr lang="en-US"/></a:p></c:txPr>'
        if turn
        else ""
    )
    cat_ax = (
        f'<c:catAx><c:axId val="{ax1}"/><c:scaling><c:orientation val="{cat_orient}"/>'
        f'</c:scaling><c:delete val="{cat_del}"/><c:axPos val="b"/>'
        f'{axis_title_xml(c.ax.get("c"), vertical=is_bar)}{cat_format}<c:majorTickMark val="out"/>'
        f'<c:minorTickMark val="none"/><c:tickLblPos val="nextTo"/>{lbl_turn}'
        f'<c:crossAx val="{ax2}"/><c:crosses val="autoZero"/>{lbl_skip}</c:catAx>'
    )
    date_unit = (c.ax.get("c") or {}).get("date") if numbers is not None else ""
    if date_unit:
        base = f'<c:baseTimeUnit val="{date_unit}"/>' if date_unit in UNITS else ""
        head, tail = cat_ax.split("<c:crossAx", 1)
        tail = tail.removesuffix("</c:catAx>").removesuffix(lbl_skip)
        cat_ax = (
            f"{head.replace('<c:catAx>', '<c:dateAx>', 1)}<c:crossAx{tail}"
            f'<c:auto val="1"/>{base}</c:dateAx>'
        )
    is_xy = kind in ("scatter", "bubble")
    v_bounds = v_major = ""
    if is_xy:
        cat_ax = x_axis_xml(c.ax.get("c"), ax1, ax2, grid=c.grid_x)
        v_ax = c.ax.get("v") or {}
        v_bounds = axis_bounds_xml(v_ax)
        v_major = f'<c:majorUnit val="{float(v_ax["major"]):.15g}"/>' if v_ax.get("major") else ""
    grid_xml = "<c:majorGridlines/>" if c.grid_y else ""
    # Points on the edges of the plot: areas and scatters unless the file says otherwise.
    mid_cat = (c.ax.get("v") or {}).get("midCat", kind.startswith(("area", "scatter", "bubble")))
    val_pos = "t" if is_bar and (c.ax.get("v") or {}).get("pos") == "t" else "l"
    val_ax = (
        f'<c:valAx><c:axId val="{ax2}"/><c:scaling><c:orientation val="minMax"/>'
        f'{v_bounds}</c:scaling><c:delete val="{val_del}"/><c:axPos val="{val_pos}"/>{grid_xml}'
        f"{axis_title_xml(c.ax.get('v'), vertical=not is_bar)}"
        f"{value_format_xml(c.ax.get('v'))}"
        f'<c:majorTickMark val="out"/><c:minorTickMark val="none"/>'
        f'<c:tickLblPos val="nextTo"/><c:crossAx val="{ax1}"/><c:crosses val="autoZero"/>'
        f'<c:crossBetween val="{"midCat" if mid_cat else "between"}"/>{v_major}</c:valAx>'
    )

    bar_kinds = ("col", "colStacked", "colPct", "bar", "barStacked", "barPct")
    v3 = c.view3d if kind in (*bar_kinds, "areaStacked", "areaPct", "pie") else None
    shaped = c.bar_shape in ("cone", "cylinder", "pyramid")
    bar_tag = "bar3DChart" if v3 or shaped else "barChart"
    deep = bool(v3 and v3.get("deep") and kind in ("col", "bar"))
    spacing = _bar_spacing_xml(c) if bar_tag == "barChart" else _deep_spacing_xml(v3)
    view3d_xml = ""
    if v3:
        view3d_xml = (
            f'<c:view3D><c:rotX val="{int(round(float(v3.get("rotX", 15))))}"/>'
            f'<c:rotY val="{int(round(float(v3.get("rotY", 20))))}"/>'
            f'<c:depthPercent val="{int(round(float(v3.get("depth", 100))))}"/>'
        )
        # Right-angle axes (oblique view) unless the chart was read in perspective.
        if v3.get("rAngAx", kind != "pie"):
            view3d_xml += '<c:rAngAx val="1"/></c:view3D>'
        else:
            persp = int(round(float(v3.get("perspective", 30))))
            view3d_xml += f'<c:rAngAx val="0"/><c:perspective val="{persp}"/></c:view3D>'

    ax3 = 50010003
    ser_del = 0 if "s" in c.ax and not (c.ax["s"] or {}).get("delete") else 1
    if deep:
        ax_ids += f'<c:axId val="{ax3}"/>'
    ser_ax = (
        f'<c:serAx><c:axId val="{ax3}"/><c:scaling><c:orientation val="minMax"/>'
        f'</c:scaling><c:delete val="{ser_del}"/><c:axPos val="b"/>'
        f"{axis_title_xml(c.ax.get('s'), vertical=True)}"
        f'<c:tickLblPos val="nextTo"/><c:crossAx val="{ax2}"/>'
        f'<c:crosses val="autoZero"/></c:serAx>'
        if deep
        else ""
    )

    # Plot area according to kind
    if kind in ("bar", "barStacked", "barPct"):
        grp = (
            "percentStacked"
            if kind == "barPct"
            else "stacked"
            if kind == "barStacked"
            else "standard"
            if deep
            else "clustered"
        )
        plot_type = (
            f'<c:{bar_tag}><c:barDir val="bar"/><c:grouping val="{grp}"/>'
            f"{all_ser}{spacing}{ax_ids}</c:{bar_tag}>"
        )
        plot_area = f"<c:plotArea><c:layout/>{plot_type}{cat_ax}{val_ax}{ser_ax}</c:plotArea>"
    elif kind in ("line", "lineMarkers"):
        plot_type = (
            f'<c:lineChart><c:grouping val="standard"/>'
            f'{all_ser}{series_lines_xml(c)}<c:marker val="1"/>{ax_ids}</c:lineChart>'
        )
        plot_area = f"<c:plotArea><c:layout/>{plot_type}{cat_ax}{val_ax}</c:plotArea>"
    elif kind in ("area", "areaStacked", "areaPct"):
        grp = (
            "percentStacked"
            if kind == "areaPct"
            else "stacked"
            if kind == "areaStacked"
            else "standard"
        )
        area_tag = "area3DChart" if v3 else "areaChart"
        plot_type = (
            f'<c:{area_tag}><c:grouping val="{grp}"/>{all_ser}{series_lines_xml(c)}'
            f"{_deep_spacing_xml(v3)}{ax_ids}</c:{area_tag}>"
        )
        plot_area = f"<c:plotArea><c:layout/>{plot_type}{cat_ax}{val_ax}</c:plotArea>"
    elif kind == "pie":
        pie_tag = "pie3DChart" if v3 else "pieChart"
        plot_type = f'<c:{pie_tag}><c:varyColors val="1"/>{all_ser}</c:{pie_tag}>'
        plot_area = f"<c:plotArea><c:layout/>{plot_type}</c:plotArea>"
    elif kind == "doughnut":
        plot_type = (
            f'<c:doughnutChart><c:varyColors val="1"/>'
            f'{all_ser}<c:holeSize val="{round(c.hole_size)}"/></c:doughnutChart>'
        )
        plot_area = f"<c:plotArea><c:layout/>{plot_type}</c:plotArea>"
    elif kind == "scatter":
        style = "smoothMarker" if any(s.smooth for s in series) else "lineMarker"
        plot_type = (
            f'<c:scatterChart><c:scatterStyle val="{style}"/><c:varyColors val="0"/>'
            f"{all_ser}{ax_ids}</c:scatterChart>"
        )
        plot_area = f"<c:plotArea><c:layout/>{plot_type}{cat_ax}{val_ax}</c:plotArea>"
    elif kind == "stock":
        plot_type = f"<c:stockChart>{all_ser}<c:hiLowLines/>{ax_ids}</c:stockChart>"
        plot_area = f"<c:plotArea><c:layout/>{plot_type}{cat_ax}{val_ax}</c:plotArea>"
    elif kind == "surface":
        ser_axis = (
            '<c:serAx><c:axId val="50010003"/><c:scaling><c:orientation val="minMax"/>'
            '</c:scaling><c:delete val="0"/><c:axPos val="b"/><c:crossAx val="50010002"/>'
            "</c:serAx>"
        )
        plot_type = (
            f'<c:surfaceChart><c:wireframe val="0"/>{all_ser}{ax_ids}'
            f'<c:axId val="50010003"/></c:surfaceChart>'
        )
        plot_area = f"<c:plotArea><c:layout/>{plot_type}{cat_ax}{val_ax}{ser_axis}</c:plotArea>"
    elif kind == "combo":
        joined = c.joined_plot()
        plot_type, sec_axes = combo_plot_xml(
            series,
            ser_xmls,
            (spacing, _bar_spacing_xml(replace(c, kind="colStacked"))),
            secondary_deleted=bool((c.ax.get("v2") or {}).get("delete")),
            joins=(joined, series_lines_xml(replace(c, kind=joined[1])) if joined else ""),
            secondary_format=value_format_xml(c.ax["v2"])
            if (c.ax.get("v2") or {}).get("fmt")
            else "",
        )
        plot_area = f"<c:plotArea><c:layout/>{plot_type}{cat_ax}{val_ax}{sec_axes}</c:plotArea>"
    elif kind == "bubble":
        plot_type = f'<c:bubbleChart><c:varyColors val="0"/>{all_ser}{ax_ids}</c:bubbleChart>'
        plot_area = f"<c:plotArea><c:layout/>{plot_type}{cat_ax}{val_ax}</c:plotArea>"
    elif kind in ("radar", "radarFilled"):
        style_val = "filled" if kind == "radarFilled" else "marker"
        plot_type = (
            f'<c:radarChart><c:radarStyle val="{style_val}"/>{all_ser}{ax_ids}</c:radarChart>'
        )
        plot_area = f"<c:plotArea><c:layout/>{plot_type}{cat_ax}{val_ax}</c:plotArea>"
    else:  # col, colStacked, colPct default
        grp = (
            "percentStacked"
            if kind == "colPct"
            else "stacked"
            if kind == "colStacked"
            else "standard"
            if deep
            else "clustered"
        )
        shape = (
            f'<c:shape val="{c.bar_shape}"/>'
            if c.bar_shape in ("cone", "cylinder", "pyramid") and bar_tag == "bar3DChart"
            else ""
        )
        plot_type = (
            f'<c:{bar_tag}><c:barDir val="col"/><c:grouping val="{grp}"/>'
            f"{all_ser}{spacing}{ax_ids}{shape}</c:{bar_tag}>"
        )
        plot_area = f"<c:plotArea><c:layout/>{plot_type}{cat_ax}{val_ax}{ser_ax}</c:plotArea>"

    plot_props = _spec_fill_xml(c.plot_bg)
    if c.plot_border:
        # Like the chart area: a plot area that names its outline and no fill has none.
        plot_props = (plot_props or "<a:noFill/>") + _area_line_xml(c.plot_border)
    if plot_props:
        end = "</c:plotArea>"
        plot_area = f"{plot_area.removesuffix(end)}<c:spPr>{plot_props}</c:spPr>{end}"

    if kind in ("pie", "doughnut"):
        plot_area = plot_area.replace("<c:layout/>", _plot_layout_xml(c), 1)
    drawn = f'<c:userShapes r:id="{html.escape(user_shapes_rid)}"/>' if user_shapes_rid else ""
    blanks = c.blanks if c.blanks in MODES else "gap"
    return (
        f"{XML_DECL}"
        f'<c:chartSpace xmlns:c="{NS_C}" xmlns:a="{NS_A}" xmlns:r="{NS_R}">'
        f'<c:date1904 val="{epoch}"/><c:lang val="en-US"/>'
        f'<c:roundedCorners val="{int(c.rounded_corners)}"/>'
        f"<c:chart>{title_xml}{view3d_xml}{walls_xml(c)}{plot_area}{legend_xml}"
        f'<c:plotVisOnly val="1"/><c:dispBlanksAs val="{blanks}"/></c:chart>'
        f"{_chart_space_props_xml(c, picture_rid)}{drawn}</c:chartSpace>"
    )


_TEXT_BG_SLOTS = frozenset({"tx1", "bg1", "dk1", "lt1"})


def _build_dml_theme(theme_accents: Sequence[str] | None) -> dict[str, str]:
    """Build a DrawingML theme slot map with ``accent1``..``accent6`` overrides."""
    theme = theme_map(None)
    if theme_accents:
        for idx, col in enumerate(theme_accents[:6], start=1):
            if col:
                theme[f"accent{idx}"] = str(col)
    return theme


def _color_of(
    fill: ET.Element,
    ns: dict[str, str],
    theme: dict[str, str] | None = None,
) -> dict[str, Any] | None:
    """Read the colour of an <a:solidFill> as a chart colour spec."""
    node = next(iter(fill), None)
    if node is None:
        return None
    tag = node.tag.split("}")[-1]
    if tag == "sysClr":
        value = node.get("lastClr")
    else:
        value = node.get("val")
    if not value:
        return None
    spec: dict[str, Any] = {"c": value if tag == "schemeClr" else f"#{value}"}
    if tag == "schemeClr" and len(node):
        # Resolve scheme colors carrying luminance/tint/shade modifiers against the theme.
        resolved = resolve_color(node, theme or theme_map(None))
        if resolved is not None:
            spec["c"] = resolved[0]
    alpha = node.find("a:alpha", ns)
    if alpha is not None:
        try:
            spec["a"] = int(alpha.get("val", "100000")) / 100000
        except ValueError:
            logger.debug("Ignoring malformed chart colour alpha", exc_info=True)
    return spec


def _parse_sp_fill_spec(
    sp_pr: ET.Element | None,
    ns: dict[str, str],
    theme: dict[str, str],
) -> dict[str, Any] | None:
    """Parse solidFill or gradFill on a chart ``<c:spPr>`` element."""
    if sp_pr is None:
        return None
    solid = sp_pr.find("a:solidFill", ns)
    if solid is not None:
        return _color_of(solid, ns, theme)
    grad = sp_pr.find("a:gradFill", ns)
    if grad is not None:
        dml_fill = parse_fill_element(grad, theme)
        if dml_fill is not None and dml_fill.stops:
            spec: dict[str, Any] = {
                "t": "grad",
                "c": dml_fill.color,
                "stops": [[p, c, a] for p, c, a in dml_fill.stops],
                "ang": dml_fill.angle,
                "path": dml_fill.grad_type,
            }
            if dml_fill.fill_to_rect is not None:
                spec["fill_to_rect"] = list(dml_fill.fill_to_rect)
            return spec
    return None


def _title_text(title_elem: ET.Element, ns: dict[str, str]) -> str:
    """The text of a title, with a line for each paragraph and after each ``a:br`` (#1309)."""
    lines = []
    for para in title_elem.iterfind(".//a:p", ns):
        parts = para.iter(f"{{{ns['a']}}}t", f"{{{ns['a']}}}br")
        lines.append("".join("\n" if el.tag.endswith("}br") else el.text or "" for el in parts))
    return "\n".join(lines).strip("\n")


def _title_text_props(
    title_elem: ET.Element,
    ns: dict[str, str],
    theme: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Size (pt), bold and colour of the chart title's text: run properties fall back to defRPr."""
    run_rpr = title_elem.find(".//a:r/a:rPr", ns)
    def_rpr = title_elem.find(".//a:defRPr", ns)
    rprs = [el for el in (run_rpr, def_rpr) if el is not None]
    props: dict[str, Any] = {}
    if not rprs:
        return props
    for rpr in rprs:
        if "sz" not in props and rpr.get("sz"):
            try:
                props["sz"] = int(rpr.get("sz", "0")) / 100.0
            except ValueError:
                logger.debug("Ignoring malformed chart title size", exc_info=True)
        if "b" not in props and rpr.get("b") is not None:
            props["b"] = rpr.get("b") in ("1", "true")
        if "color" not in props:
            solid = rpr.find("a:solidFill", ns)
            spec = _color_of(solid, ns, theme) if solid is not None else None
            if spec is not None:
                props["color"] = spec["c"]
        # Underline and drop shadow of the title text (#772).
        if "u" not in props and rpr.get("u") not in (None, "none", "0", "false"):
            props["u"] = True
        if "shadow" not in props:
            shdw = rpr.find("a:effectLst/a:outerShdw", ns)
            if shdw is not None:
                props["shadow"] = _title_shadow(shdw, ns, theme)
        if "effects" not in props and (effects := parse_title_effects(rpr, theme)):
            props["effects"] = effects
    return props


def _title_shadow(
    shdw: ET.Element, ns: dict[str, str], theme: dict[str, str] | None
) -> dict[str, Any]:
    """An ``a:outerShdw`` as offset (points), blur (points), colour and alpha."""
    import math

    def emu(name: str, default: int = 0) -> float:
        try:
            return int(shdw.get(name, default)) / 12700.0
        except ValueError:
            return default / 12700.0

    try:
        ang = math.radians(int(shdw.get("dir", "2700000")) / 60000.0)
    except ValueError:
        ang = math.radians(45.0)
    dist = emu("dist", 38100)
    color, alpha = "#000000", 0.4
    node = next(iter(shdw), None)
    if node is not None:
        resolved = resolve_color(node, theme or theme_map(None))
        if resolved is not None:
            color, alpha = resolved[0], resolved[1]
    return {
        "dx": dist * math.cos(ang),
        "dy": dist * math.sin(ang),
        "blur": emu("blurRad"),
        "color": color,
        "alpha": alpha,
    }


def _stated_border(
    line: ET.Element | None, ns: dict[str, str], theme: dict[str, str]
) -> dict[str, Any] | None:
    """Colour, width in points (``w``) and ``dash`` of a chart area's outline.

    None without a colour.
    """
    solid = line.find("a:solidFill", ns) if line is not None else None
    spec = _color_of(solid, ns, theme) if solid is not None else None
    if line is None or spec is None:
        return None
    if str(spec["c"]).startswith("accent"):
        spec["c"] = theme.get(spec["c"], spec["c"])
    # 9525 EMU is the width of an outline that names none.
    width = safe_size(line.get("w", "9525"))
    spec["w"] = width / 12700.0 if width else 0.75
    if dash := _preset_dash(line, ns):
        spec["dash"] = dash
    return spec


def _series_border(
    sp_pr: ET.Element | None, ns: dict[str, str], theme: dict[str, str]
) -> dict[str, Any] | None:
    """Outline of a series' bars (#1241); None when the file leaves it to Office."""
    line = sp_pr.find("a:ln", ns) if sp_pr is not None else None
    if line is None:
        return None
    if line.find("a:noFill", ns) is not None:
        return {"t": "none"}
    found = first_color(line.find("a:solidFill", ns), theme)
    if found is None:
        return None
    spec: dict[str, Any] = {"c": found[0]}
    if found[1] < 1.0:
        spec["a"] = found[1]
    width = safe_size(line.get("w", "9525"))
    spec["w"] = width / 12700.0 if width else 0.75
    dash = line.find("a:prstDash", ns)
    if dash is not None and dash.get("val", "solid") in DASH_PATTERNS:
        spec["dash"] = dash.get("val", "solid")
    return spec


def _preset_dash(line: ET.Element, ns: dict[str, str]) -> str:
    """The dashes of an ``a:ln``, empty for a line without any."""
    dash = line.find("a:prstDash", ns)
    name = dash.get("val", "solid") if dash is not None else "solid"
    return name if DASH_PATTERNS.get(name) else ""


def _series_border_xml(border: dict[str, Any] | None) -> str:
    """``a:ln`` of a series' bars, empty when the outline is Office's own."""
    if not border:
        return ""
    return _area_line_xml(border)


def _read_box(
    el: ET.Element | None, ns: dict[str, str], theme: dict[str, str]
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Fill and outline of the box around a title or legend (#1234)."""
    sp_pr = el.find("c:spPr", ns) if el is not None else None
    if sp_pr is None:
        return None, None
    fill = _parse_sp_fill_spec(sp_pr, ns, theme)
    border = _stated_border(sp_pr.find("a:ln", ns), ns, theme)
    for spec in (fill, border):
        if spec is not None:  # a plain theme colour is only named
            name = str(spec.get("c"))
            spec["c"] = theme.get(SCHEME_ALIASES.get(name, name), name)
    return fill, border


def _apply_worksheet_defaults(
    chart: ChartData,
    root: ET.Element,
    chart_elem: ET.Element,
    ns: dict[str, str],
    theme: dict[str, str] | None = None,
    *,
    implicit_fill: bool = True,
) -> None:
    """Fill in what Excel draws for a worksheet chart when the file leaves it implicit."""
    sp_pr = root.find("c:spPr", ns)
    dml_theme = theme or theme_map(None)

    chart.bg = {"c": WORKSHEET_CHART_FILL} if implicit_fill else None
    if sp_pr is not None:
        if sp_pr.find("a:noFill", ns) is not None:
            chart.bg = None
        else:
            parsed_bg = _parse_sp_fill_spec(sp_pr, ns, dml_theme)
            if parsed_bg is not None:
                chart.bg = parsed_bg

    chart.border = {"c": WORKSHEET_CHART_BORDER}
    line = sp_pr.find("a:ln", ns) if sp_pr is not None else None
    if line is not None:
        stated = _stated_border(line, ns, dml_theme)
        if line.find("a:noFill", ns) is not None:
            chart.border = {"t": "none"}
        elif stated is not None:
            if stated["w"] == 0.75:
                del stated["w"]  # as thin as the one Excel draws by itself
            chart.border = stated

    _resolve_auto_title(chart, chart_elem, ns)


def _resolve_auto_title(chart: ChartData, chart_elem: ET.Element, ns: dict[str, str]) -> None:
    """Office's automatic title: a text-less <c:title> or an undeleted auto title."""
    if chart.title:
        return
    title_elem = chart_elem.find("c:title", ns)
    if title_elem is not None:
        linked = title_elem.find("c:tx//c:v", ns)
        if linked is not None and linked.text:
            chart.title = linked.text
        elif len(chart.series) == 1 and _single_series_named(chart_elem, ns):
            chart.title = chart.series[0].name
        elif chart.series:  # a chart without any series is blank (#1409)
            # Office's placeholder, in the language of the application
            chart.title = safe_tr("图表标题")
        return
    deleted = chart_elem.find("c:autoTitleDeleted", ns)
    is_deleted = deleted is not None and deleted.get("val", "1") in ("1", "true")
    if not is_deleted and len(chart.series) == 1 and _single_series_named(chart_elem, ns):
        chart.title = chart.series[0].name


def _single_series_named(chart_elem: ET.Element, ns: dict[str, str]) -> bool:
    """True when the chart's series carries its own name (``c:ser/c:tx``); an unnamed
    series only has the "Series 1" label made up for it, which Office never shows as
    the automatic title."""
    return chart_elem.find(".//c:ser/c:tx", ns) is not None


def _chart_style_number(root: Any, ns: dict[str, str]) -> int | None:
    """The chart's built-in style (``c:style``, or ``c14:style`` inside mc:AlternateContent)."""
    node = root.find("c:style", ns)
    if node is None:
        for child in root:
            if not str(child.tag).endswith("}AlternateContent"):
                continue
            for el in child.iter():
                if str(el.tag).endswith("}style") and el.get("val"):
                    node = el
                    break
            if node is not None:
                break
    if node is None:
        return None
    try:
        return int(node.get("val") or "")
    except ValueError:
        return None


def chart_style_palette(
    style: int | None, n_series: int, theme_accents: Sequence[str] | None = None
) -> list[str] | None:
    """Automatic series colours of a built-in chart style, or None for the colourful default.

    Styles come in rows of eight: the first of each row is greyscale, the second cycles
    the accents (the default, style 2), and the other six are shades of one accent, so
    style 13 colours every series in shades of accent 3.
    """
    if style is None or not 1 <= style <= 48:
        return None
    from atboffice.modules.presentation.chart.model import CH_PALETTE

    accents = list(theme_accents) if theme_accents and len(theme_accents) >= 6 else CH_PALETTE
    slot = (style - 1) % 8
    if slot == 1:
        return None
    base = "#808080" if slot == 0 else accents[slot - 2]
    n = max(1, n_series)
    if n == 1:
        return [base if slot else "#595959"]
    from PySide6.QtGui import QColor

    out: list[str] = []
    for i in range(n):
        # Darkest first, lightest last, the way Office spreads one accent over the series.
        t = i / (n - 1)
        c = QColor(base)
        h, s_, l_, a = c.getHslF()
        light = l_ * (0.55 + 0.45 * (t * 2)) if t <= 0.5 else l_ + (1.0 - l_) * (t - 0.5) * 1.1
        c.setHslF(h, s_, max(0.0, min(0.95, light)), a)
        out.append(c.name().upper())
    return out


def _parse_gap(el: ET.Element | None, key: str) -> dict[str, float]:
    """``{key: percent}`` from ``c:gapWidth`` or ``c:gapDepth``; empty when it is not stated."""
    try:
        return {key: max(0.0, min(500.0, float(el.get("val", ""))))} if el is not None else {}
    except ValueError:
        return {}


def _parse_hole_size(plot: ET.Element | None, ns: dict[str, str]) -> float:
    """Percent of a doughnut chart its hole takes, from ``c:holeSize``; 50 when not stated."""
    el = plot.find("c:holeSize", ns) if plot is not None else None
    try:
        # A percent sign is allowed.
        size = float(el.get("val", "50").rstrip("%")) if el is not None else 50.0
    except ValueError:
        logger.debug("Ignoring a malformed doughnut hole size", exc_info=True)
        return 50.0
    return max(1.0, min(90.0, size))


def _parse_overlap(el: ET.Element | None) -> float | None:
    """Percent a bar covers of its neighbour, from ``c:overlap``; None when not stated."""
    try:
        return max(-100.0, min(100.0, float(el.get("val", "")))) if el is not None else None
    except ValueError:
        return None


def _bar_spacing_xml(c: ChartData) -> str:
    """``c:gapWidth`` and ``c:overlap`` of flat bars, where the chart states them."""
    xml = "" if c.gap_width is None else f'<c:gapWidth val="{round(c.gap_width)}"/>'
    if c.kind in ("col", "bar", "combo"):
        overlap = c.overlap
    else:  # stacked, or Office would draw the parts side by side
        overlap = 100
    if overlap is not None:
        xml += f'<c:overlap val="{round(overlap)}"/>'
    return xml


def _deep_spacing_xml(v3: dict[str, Any] | None) -> str:
    """``c:gapWidth`` and ``c:gapDepth`` of 3-D bars, where the chart states them."""
    return "".join(
        f'<c:{tag} val="{round(v3[key])}"/>'
        for key, tag in (("gap", "gapWidth"), ("gapDepth", "gapDepth"))
        if v3 and v3.get(key) is not None
    )


def _parse_view3d(
    v3: ET.Element | None, ns: dict[str, str], rot_x: float = 15.0, rot_y: float = 20.0
) -> dict[str, Any]:
    """Read c:view3D; ``rot_x`` and ``rot_y`` are Office's defaults for the chart type."""

    def num(tag: str, default: float) -> float:
        node = v3.find(f"c:{tag}", ns) if v3 is not None else None
        try:
            return float(node.get("val")) if node is not None else default
        except (TypeError, ValueError):
            return default

    out: dict[str, Any] = {
        "rotX": num("rotX", rot_x),
        "rotY": num("rotY", rot_y),
        "depth": num("depthPercent", 100.0),
    }
    # Without right-angle axes (an absent rAngAx is off) Office draws the chart in
    # perspective (#770); the keys are only kept then.
    r_ang = v3.find("c:rAngAx", ns) if v3 is not None else None
    if r_ang is None or (r_ang.get("val") or "1") not in ("1", "true"):
        out["rAngAx"] = False
        out["perspective"] = num("perspective", 30.0)
    return out


def _parse_explosion(ser: ET.Element, ns: dict[str, str]) -> float:
    """How far the slices of a pie stand apart, in percent of its radius."""
    el = ser.find("c:explosion", ns)
    try:
        return max(0.0, min(400.0, float(el.get("val", "0")))) if el is not None else 0.0
    except ValueError:
        logger.debug("Ignoring a malformed pie explosion", exc_info=True)
        return 0.0


def _extract_sp_pr_color(
    sp_pr: ET.Element | None,
    ns: dict[str, str],
    theme: dict[str, str],
) -> str:
    """Extract the primary fill or line color from ``<c:spPr>``, ignoring ``a:effectLst``."""
    if sp_pr is None:
        return ""

    def _from_fill_parent(parent: ET.Element | None) -> str:
        if parent is None:
            return ""
        solid = parent.find("a:solidFill", ns)
        if solid is not None:
            node = next(iter(solid), None)
            res = resolve_color(node, theme) if node is not None else None
            if res is not None:
                return res[0]
        grad = parent.find("a:gradFill", ns)
        if grad is not None:
            gs_list = grad.findall("a:gsLst/a:gs", ns)
            if gs_list:
                # Prefer middle stop (pos ~50%) so 3-stop bevel gradients yield the true accent.
                mid_gs = min(
                    gs_list,
                    key=lambda g: abs(int(g.get("pos", "0") or "0") - 50000),
                )
                node = next(iter(mid_gs), None)
                res = resolve_color(node, theme) if node is not None else None
                if res is not None:
                    return res[0]
        fg = parent.find("a:pattFill/a:fgClr", ns)
        if fg is not None:
            node = next(iter(fg), None)
            res = resolve_color(node, theme) if node is not None else None
            if res is not None:
                return res[0]
        return ""

    col = _from_fill_parent(sp_pr)
    if col:
        return col
    return _from_fill_parent(sp_pr.find("a:ln", ns))


#: Turns of category labels that are kept, in degrees; any other is chosen when painting.
_LABEL_TURNS = {"0": 0, "-5400000": -90}


def _num_points(parent: ET.Element | None, ns: dict[str, str]) -> list[float]:
    """Values of a numeric data source (``c:numRef``/``c:numLit``) in point order.

    A point that is missing or not a number reads as 0, the way Office plots it.
    """
    if parent is None:
        return []
    cache = parent.find(".//c:numCache", ns)
    if cache is None:
        cache = parent.find(".//c:numLit", ns)
    if cache is None:
        return []
    by_idx: dict[int, float] = {}
    for pt in cache.findall("c:pt", ns):
        v_el = pt.find("c:v", ns)
        try:
            idx = int(pt.get("idx", len(by_idx)))
            by_idx[idx] = float((v_el.text if v_el is not None else "") or "0")
        except ValueError:
            continue
    count_el = cache.find("c:ptCount", ns)
    try:
        count = int(count_el.get("val", "0")) if count_el is not None else 0
    except ValueError:
        count = 0
    count = max(count, max(by_idx, default=-1) + 1)
    return [by_idx.get(i, 0.0) for i in range(count)]


def _x_points(parent: ET.Element | None, ns: dict[str, str], n_points: int) -> list[float]:
    """X values of a scatter or bubble series.

    Office plots text X values (``c:strRef``/``c:strLit``) as 1, 2, 3, ...; so do we.
    """
    if parent is None:
        return []
    if parent.find(".//c:numCache", ns) is not None or parent.find(".//c:numLit", ns) is not None:
        return _num_points(parent, ns)
    return [float(i + 1) for i in range(n_points)]


def parse_chart_xml(
    xml_content: str | bytes,
    *,
    worksheet_defaults: bool = False,
    implicit_fill: bool = True,
    theme_accents: Sequence[str] | None = None,
    auto_title: bool = False,
    picture_of: PictureOf | None = None,
    part_of: PartOf | None = None,
) -> ChartData:
    """Parse a DrawingML <c:chartSpace> XML string or bytes into ChartData.

    With ``worksheet_defaults``, implicit chart-area and automatic-title
    properties resolve the way Excel draws them on a worksheet; ``auto_title``
    applies only the automatic title (PowerPoint). ``implicit_fill`` off leaves a
    chart area without a fill of its own transparent, as Word does (#868).
    ``theme_accents`` (accent1..accent6 as "#RRGGBB") resolve series scheme colours
    and colour series that set none. ``picture_of`` gives the pictures the chart's own
    relationships name; without it a picture behind the chart is left out. ``part_of``
    gives any other part they name; without it the shapes drawn on the chart are left out.
    """
    if isinstance(xml_content, str):
        xml_text = xml_content
    else:
        xml_text = xml_content.decode("utf-8", errors="ignore")
    if STRICT_PREFIX in xml_text:  # ISO/IEC 29500 Strict names and percentages (#1112)
        xml_text = part_to_transitional(xml_text.encode("utf-8")).decode("utf-8")
    root = ET.fromstring(xml_text)

    # Namespaces
    ns = {"c": NS_C, "a": NS_A}
    dml_theme = _build_dml_theme(theme_accents)

    chart_elem = root.find("c:chart", ns)
    if chart_elem is None:
        return ChartData.create_sample()

    # Title
    title = ""
    title_elem = chart_elem.find("c:title", ns)
    if title_elem is not None:
        title = _title_text(title_elem, ns)

    # Legend
    legend = "none"
    legend_elem = chart_elem.find("c:legend", ns)
    if legend_elem is not None:
        pos_elem = legend_elem.find("c:legendPos", ns)
        legend = pos_elem.get("val", "r") if pos_elem is not None else "r"

    plot_elem = chart_elem.find("c:plotArea", ns)
    if plot_elem is None:
        empty_chart = ChartData(title=title, legend=legend)
        if worksheet_defaults:
            _apply_worksheet_defaults(
                empty_chart, root, chart_elem, ns, dml_theme, implicit_fill=implicit_fill
            )
        return empty_chart

    # Determine kind from plot children
    kind = "col"
    view3d: dict[str, Any] | None = None
    chart_type_elem = None
    for child in plot_elem:
        tag_name = child.tag.split("}")[-1]
        if tag_name.endswith("Chart"):
            chart_type_elem = child
            if tag_name in ("barChart", "bar3DChart"):
                bar_dir = child.find("c:barDir", ns)
                grouping = child.find("c:grouping", ns)
                grp_val = grouping.get("val") if grouping is not None else "clustered"
                if tag_name == "bar3DChart":
                    view3d = _parse_view3d(chart_elem.find("c:view3D", ns), ns)
                    view3d["deep"] = grp_val == "standard"
                    view3d.update(_parse_gap(child.find("c:gapWidth", ns), "gap"))
                    view3d.update(_parse_gap(child.find("c:gapDepth", ns), "gapDepth"))
                is_h_bar = bar_dir is not None and bar_dir.get("val") == "bar"
                if is_h_bar:
                    kind = (
                        "barPct"
                        if grp_val == "percentStacked"
                        else "barStacked"
                        if grp_val == "stacked"
                        else "bar"
                    )
                else:
                    kind = (
                        "colPct"
                        if grp_val == "percentStacked"
                        else "colStacked"
                        if grp_val == "stacked"
                        else "col"
                    )
            elif tag_name in ("lineChart", "line3DChart"):
                marker_elem = child.find("c:marker", ns)
                kind = "lineMarkers" if marker_elem is not None else "line"
            elif tag_name in ("areaChart", "area3DChart"):
                grouping = child.find("c:grouping", ns)
                grp_val = grouping.get("val") if grouping is not None else "standard"
                kind = (
                    "areaPct"
                    if grp_val == "percentStacked"
                    else "areaStacked"
                    if grp_val == "stacked"
                    else "area"
                )
                if tag_name == "area3DChart" and kind != "area":
                    # Areas in depth rows of their own are still drawn flat (#1323).
                    view3d = _parse_view3d(chart_elem.find("c:view3D", ns), ns)
                    view3d.update(_parse_gap(child.find("c:gapDepth", ns), "gapDepth"))
            elif tag_name in ("pieChart", "pie3DChart", "ofPieChart"):
                kind = "pie"
                if tag_name == "pie3DChart":
                    view3d = _parse_view3d(chart_elem.find("c:view3D", ns), ns, 30.0, 0.0)
            elif tag_name == "doughnutChart":
                kind = "doughnut"
            elif tag_name == "scatterChart":
                kind = "scatter"
            elif tag_name == "bubbleChart":
                kind = "bubble"
            elif tag_name == "stockChart":
                kind = "stock"
            elif tag_name in ("surfaceChart", "surface3DChart"):
                kind = "surface"
            elif tag_name == "radarChart":
                radar_style = child.find("c:radarStyle", ns)
                is_filled = radar_style is not None and radar_style.get("val") == "filled"
                kind = "radarFilled" if is_filled else "radar"
            break

    # Parse categories and series
    plot_groups: list[Any] = []
    ser_groups: list[tuple[int, Any]] = []
    secondary: list[bool] = []
    shape_el = None
    cats: list[str] = []
    number_cats: dict[str, Any] = {}
    cat_groups: list[list[tuple[int, str]]] = []
    series_list: list[SeriesData] = []

    if chart_type_elem is not None:
        # Columns, areas and lines in one plot area make a combo, its series in file order.
        plot_groups = modelled_groups(plot_elem)
        ser_groups = [(gi, el) for gi, g in enumerate(plot_groups) for el in g.findall("c:ser", ns)]
        ser_elems = [el for _gi, el in ser_groups]
        group_of = {id(el): gi for gi, el in ser_groups}
        if len(plot_groups) > 1:
            kind = "combo"
            secondary = secondary_groups(plot_elem, plot_groups)
        shape_el = chart_type_elem.find("c:shape", ns)
        color_numbers = [_series_number(el, ns, i) for i, el in enumerate(ser_elems)]
        # Excel has at most 255 series; a larger number is not one to size a list by.
        shades = min(max([*color_numbers, len(ser_elems) - 1]) + 1, max(255, len(ser_elems)))
        style_palette = chart_style_palette(_chart_style_number(root, ns), shades, theme_accents)
        series_theme = dml_theme if theme_accents else {}
        for s_idx, ser in enumerate(ser_elems):
            group = plot_groups[group_of[id(ser)]]
            plot = group_kind(group) if kind == "combo" else ""
            is_secondary = kind == "combo" and secondary[group_of[id(ser)]]
            # Office colours by the series' own number, which the file order may not follow.
            color_idx = color_numbers[s_idx]
            # Name
            name_node = ser.find("c:tx//c:v", ns)  # its own: a data label may have a c:tx too
            if name_node is None:
                name_node = ser.find("c:tx//a:t", ns)
            ser_name = (
                name_node.text
                if name_node is not None and name_node.text
                else f"Series {s_idx + 1}"
            )

            # Color (inspect direct spPr fill/line and marker, never effectLst shadows)
            ser_sp = ser.find("c:spPr", ns)
            col_hex = _extract_sp_pr_color(ser_sp, ns, series_theme)
            if not col_hex:
                col_hex = _extract_sp_pr_color(ser.find("c:marker/c:spPr", ns), ns, series_theme)
            has_explicit_fill = ser_sp is not None and any(
                ser_sp.find(f"a:{fill}", ns) is not None
                for fill in ("solidFill", "gradFill", "pattFill", "blipFill", "noFill")
            )
            if not col_hex:
                if style_palette is not None and not has_explicit_fill:
                    col_hex = style_palette[color_idx % len(style_palette)]
                elif theme_accents:
                    # Office's automatic series colours cycle through the theme accents
                    col_hex = theme_accents[color_idx % len(theme_accents)]
                elif color_idx != s_idx:
                    col_hex = CH_PALETTE[color_idx % len(CH_PALETTE)]

            # Marker
            marker_dict: dict[str, Any] | None = None
            m_el = ser.find("c:marker", ns)
            if m_el is not None:
                sym_el = m_el.find("c:symbol", ns)
                sym_val = sym_el.get("val", "") if sym_el is not None else ""
                if sym_val:
                    marker_dict = {"sym": sym_val}
                    sz_el = m_el.find("c:size", ns)
                    if sz_el is not None and sz_el.get("val"):
                        try:
                            marker_dict["size"] = float(sz_el.get("val", "6"))
                        except ValueError:
                            logger.debug("Ignoring malformed chart marker size", exc_info=True)

            if marker_dict is None and kind == "combo" and plain_line_group(group):
                marker_dict = {"sym": "none"}

            # Categories (from first series if available; for multi-level, take leaf level)
            if not cats:
                levels = ser.findall(".//c:cat//c:multiLvlStrCache/c:lvl", ns)
                for outer in levels[1:]:
                    groups = []
                    for pt in outer.findall("c:pt", ns):
                        try:
                            groups.append((int(pt.get("idx", "0")), pt.findtext("c:v", "", ns)))
                        except ValueError:
                            logger.debug("Ignoring malformed category level point", exc_info=True)
                    cat_groups.append(sorted(groups))
                if levels:
                    cats = point_texts(levels[0], ns)
                else:
                    cats, number_cats = read_categories(ser, root, plot_elem, ns)

            # Values
            vals = read_values(ser.find("c:val", ns), ns)

            xs: list[float] = []
            sizes: list[float] = []
            line_spec: dict[str, Any] | None = None
            smooth = bubble3d = False
            if kind in ("scatter", "bubble"):
                vals = _num_points(ser.find("c:yVal", ns), ns)
                xs = _x_points(ser.find("c:xVal", ns), ns, len(vals))
                if kind == "bubble":
                    sizes = _num_points(ser.find("c:bubbleSize", ns), ns)
                    ball = ser.find("c:bubble3D", ns)
                    bubble3d = ball is not None and ball.get("val", "1") in ("1", "true")
                else:
                    # A series line is drawn unless its outline is switched off.
                    no_line = ser_sp is not None and ser_sp.find("a:ln/a:noFill", ns) is not None
                    line_spec = None if no_line else {"type": "solid"}
                    smooth_el = ser.find("c:smooth", ns)
                    smooth = smooth_el is not None and smooth_el.get("val", "1") in ("1", "true")

            if (kind.startswith("line") or plot == "line") and ser_sp is not None:
                ln_el = ser_sp.find("a:ln", ns)
                if ln_el is not None and ln_el.find("a:noFill", ns) is not None:
                    # In a 3-D chart that is only the outline of a ribbon, which has a fill.
                    ribbon = group.tag == f"{{{NS_C}}}line3DChart"
                    if not ribbon or ser_sp.find("a:noFill", ns) is not None:
                        line_spec = {"type": "none"}
                elif ln_el is not None and (ln_el.get("w") or "").isdigit():
                    line_spec = {"type": "solid", "w": int(ln_el.get("w", "0")) / 9525}

            def color_of(sp_pr: Any) -> str:
                return _extract_sp_pr_color(sp_pr, ns, dml_theme)

            # Label text without a colour of its own: the chart's text colour, else black
            # on a pie, whose built-in labels are white.
            lbl_color = color_of(root.find("c:txPr//a:defRPr", ns))
            if not lbl_color and kind in ("pie", "doughnut"):
                lbl_color = "#000000"
            d_lbls = ser.find("c:dLbls", ns)
            if d_lbls is None:
                d_lbls = group.find("c:dLbls", ns)
            fill_spec: dict[str, Any] | None = None
            if (plot or kind).startswith("area") and ser_sp is not None:
                # An area is solid unless its fill has an alpha of its own.
                alpha = ser_sp.find("a:solidFill/*/a:alpha", ns)
                if alpha is not None and (alpha.get("val") or "").isdigit():
                    fill_spec = {"a": int(alpha.get("val", "100000")) / 100000}
            is_bar = (plot or kind).startswith(("col", "bar"))
            series_list.append(
                SeriesData(
                    name=ser_name,
                    vals=vals,
                    color=col_hex,
                    xs=xs,
                    sizes=sizes,
                    fill=fill_spec,
                    line=line_spec,
                    marker=marker_dict,
                    smooth=smooth,
                    bubble3d=bubble3d,
                    expl=_parse_explosion(ser, ns) if kind in ("pie", "doughnut") else 0.0,
                    trend=parse_trend(ser, ns),
                    err=parse_error_bars(ser, ns),
                    secondary=is_secondary,
                    plot=stored_plot(plot, is_secondary) if plot else "",
                    point_colors=parse_point_colors(ser, ns, color_of),
                    border=_series_border(ser_sp, ns, dml_theme) if is_bar else None,
                    lbl=parse_labels(
                        d_lbls,
                        ns,
                        color_of,
                        lbl_color,
                        ser.find("c:yVal" if ser.find("c:val", ns) is None else "c:val", ns),
                        dml_theme,
                    ),
                )
            )

    if not cats:
        max_vals = max((len(s.vals) for s in series_list), default=0)
        cats = [str(i + 1) for i in range(max_vals)]

    # Major gridlines & axis/legend styling
    grid_y = bool(plot_elem.find(".//c:valAx//c:majorGridlines", ns) is not None)
    grid_x = False
    ax_styles: dict[str, Any] = {"c": {"num": number_cats}} if number_cats else {}
    cat_ax_el = plot_elem.find("c:catAx", ns)
    if cat_ax_el is None:
        cat_ax_el = plot_elem.find("c:dateAx", ns)
    if cat_ax_el is not None:
        if date_unit := read_date_axis(cat_ax_el, number_cats, ns):
            ax_styles.setdefault("c", {})["date"] = date_unit
        orient = cat_ax_el.find("c:scaling/c:orientation", ns)
        if orient is not None and orient.get("val") == "maxMin":
            ax_styles.setdefault("c", {})["rev"] = True
        turn = cat_ax_el.find("c:txPr/a:bodyPr", ns)
        if turn is not None and turn.get("rot") in _LABEL_TURNS:
            ax_styles.setdefault("c", {})["rot"] = _LABEL_TURNS[turn.get("rot", "")]
        skip = cat_ax_el.find("c:tickLblSkip", ns)
        if skip is not None and (skip.get("val") or "").isdigit() and int(skip.get("val", "0")):
            ax_styles.setdefault("c", {})["tick_lbl_skip"] = int(skip.get("val", "0"))
        cat_tx = cat_ax_el.find(".//c:txPr//a:defRPr/a:solidFill", ns)
        cat_spec = _color_of(cat_tx, ns, dml_theme) if cat_tx is not None else None
        if cat_spec is not None:
            ax_styles.setdefault("c", {})["color"] = cat_spec["c"]
        cat_ln = cat_ax_el.find("c:spPr/a:ln/a:solidFill", ns)
        cat_ln_spec = _color_of(cat_ln, ns, dml_theme) if cat_ln is not None else None
        if cat_ln_spec is not None:
            ax_styles.setdefault("c", {})["line"] = cat_ln_spec
    val_ax_el = plot_elem.find("c:valAx", ns)
    if (kind == "combo" or kind.startswith("line")) and val_ax_el is not None:
        cross = val_ax_el.find("c:crossBetween", ns)
        if cross is not None and cross.get("val") == "midCat":
            ax_styles.setdefault("v", {})["midCat"] = True
    xy_axes = plot_elem.findall("c:valAx", ns) if kind in ("scatter", "bubble") else []
    if len(xy_axes) > 1:  # the X axis of a scatter chart is stored like a category axis
        along = [ax for ax in xy_axes if _ax_pos(ax, ns) in ("b", "t")]
        up = [ax for ax in xy_axes if ax not in along]
        titled = (("c", along[0] if along else None), ("v", up[0] if up else None))
        grid_x, grid_y = (
            any(ax.find("c:majorGridlines", ns) is not None for ax in axes) for axes in (along, up)
        )
        x_grid = along[0].find("c:majorGridlines/c:spPr/a:ln/a:solidFill", ns) if along else None
        x_grid_spec = _color_of(x_grid, ns, dml_theme) if x_grid is not None else None
        if x_grid_spec is not None:
            ax_styles.setdefault("c", {})["grid"] = x_grid_spec
    else:
        titled = (("c", cat_ax_el), ("v", val_ax_el))
    for key, ax_el in titled:
        _read_axis_text(ax_el, key, ns, dml_theme, ax_styles)
        if xy_axes:
            _read_axis_bounds(ax_el, key, ns, ax_styles)
    if val_ax_el is not None:
        val_tx = val_ax_el.find(".//c:txPr//a:defRPr/a:solidFill", ns)
        val_spec = _color_of(val_tx, ns, dml_theme) if val_tx is not None else None
        if val_spec is not None:
            ax_styles.setdefault("v", {})["color"] = val_spec["c"]
        val_grid = val_ax_el.find("c:majorGridlines/c:spPr/a:ln/a:solidFill", ns)
        grid_spec = _color_of(val_grid, ns, dml_theme) if val_grid is not None else None
        if grid_spec is not None:
            ax_styles.setdefault("v", {})["grid"] = grid_spec
        val_ln = val_ax_el.find("c:spPr/a:ln/a:solidFill", ns)
        val_ln_spec = _color_of(val_ln, ns, dml_theme) if val_ln is not None else None
        if val_ln_spec is not None:
            ax_styles.setdefault("v", {})["line"] = val_ln_spec
    _read_tick_marks(plot_elem, ns, ax_styles, xy=kind in ("scatter", "bubble"))
    _read_axis_text(plot_elem.find("c:serAx", ns), "s", ns, dml_theme, ax_styles)
    if any(secondary):
        look = _secondary_axis_look(
            secondary_value_axis(plot_elem, plot_groups, secondary), ns, dml_theme
        )
        if look:
            ax_styles["v2"] = look
    value_axes: dict[str, ET.Element | None] = {}
    if series_list:
        value_axes = {key: ax for key, ax in titled if key == "v" or xy_axes}
    if any(secondary):
        value_axes["v2"] = secondary_value_axis(plot_elem, plot_groups, secondary)
    _read_value_formats(
        ax_styles,
        value_axes,
        [(el, bool(secondary) and secondary[gi]) for gi, el in ser_groups],
        root,
        ns,
    )
    if legend_elem is not None:
        leg_tx = legend_elem.find(".//a:defRPr/a:solidFill", ns)
        leg_spec = _color_of(leg_tx, ns, dml_theme) if leg_tx is not None else None
        if leg_spec is not None:
            ax_styles["legendColor"] = leg_spec["c"]
        leg_size = _text_size(legend_elem, ns)
        if leg_size is not None:
            ax_styles["legendSize"] = leg_size

    plot_bg = _parse_sp_fill_spec(plot_elem.find("c:spPr", ns), ns, dml_theme)

    plot_border = _stated_border(plot_elem.find("c:spPr/a:ln", ns), ns, dml_theme)

    chart = ChartData(
        v=2,
        kind=kind,
        title=title,
        legend=legend,
        grid_y=grid_y,
        grid_x=grid_x,
        cats=cats,
        series=series_list,
        ax=ax_styles,
        plot_bg=plot_bg,
        plot_border=plot_border,
        view3d=view3d,
        cat_groups=cat_groups,
        blanks=read_mode(chart_elem, ns),
    )
    own_size = _text_size(root, ns)
    if own_size is not None:
        chart.fsz, chart.fsz_own = own_size, True
    for name, tag in (("floor", "c:floor"), ("wall", "c:backWall"), ("wall", "c:sideWall")):
        if getattr(chart, name) is None and view3d is not None:
            wall_el = chart_elem.find(f"{tag}/c:spPr", ns)
            setattr(chart, name, _wall_fill(wall_el, ns, dml_theme))
    bars = next((g for g in plot_groups if g.tag == f"{{{NS_C}}}barChart"), None)
    if bars is not None:
        chart.gap_width = _parse_gap(bars.find("c:gapWidth", ns), "gap").get("gap")
        # Stacked bars always overlap fully; kept, it would pile the bars up on one spot
        # once the chart is made a clustered one.
        if kind in ("col", "bar", "combo"):
            chart.overlap = _parse_overlap(bars.find("c:overlap", ns))
    if kind == "doughnut":
        chart.hole_size = _parse_hole_size(chart_type_elem, ns)
    parse_series_lines(chart, plot_elem, ns)
    lift_common_labels(chart)
    if shape_el is not None and shape_el.get("val") in ("cone", "cylinder", "pyramid"):
        chart.bar_shape = str(shape_el.get("val"))
    if title_elem is not None:
        chart.title_tx = _title_text_props(title_elem, ns, dml_theme)
        chart.title_bg, chart.title_border = _read_box(title_elem, ns, dml_theme)
        chart.title_layout = read_layout(title_elem, ns)
        chart.title_shadow = read_shadow(title_elem, dml_theme)
    chart.legend_bg, chart.legend_border = _read_box(legend_elem, ns, dml_theme)
    chart.legend_layout = read_layout(legend_elem, ns)
    chart.legend_shadow = read_shadow(legend_elem, dml_theme)
    chart.shadow = read_shadow(root, dml_theme)
    rounded = root.find("c:roundedCorners", ns)
    chart.rounded_corners = rounded is not None and rounded.get("val", "1") in ("1", "true")
    if worksheet_defaults:
        _apply_worksheet_defaults(
            chart, root, chart_elem, ns, dml_theme, implicit_fill=implicit_fill
        )
    elif auto_title:
        _resolve_auto_title(chart, chart_elem, ns)
    if not worksheet_defaults and chart.bg is None:
        space_pr = root.find("c:spPr", ns)
        parsed_space_bg = _parse_sp_fill_spec(space_pr, ns, dml_theme)
        if parsed_space_bg is None and picture_of is not None:
            parsed_space_bg = read_picture_fill(space_pr, ns, picture_of)
        if parsed_space_bg is not None:
            chart.bg = parsed_space_bg
    if not worksheet_defaults:
        chart.border = _stated_border(root.find("c:spPr/a:ln", ns), ns, dml_theme)
    if part_of is not None:
        chart.user_shapes = read_user_shapes(root, dml_theme, part_of)
    return chart


def _read_value_formats(
    ax_styles: dict[str, Any],
    axes: dict[str, ET.Element | None],
    series: Sequence[tuple[ET.Element, bool]],
    root: ET.Element,
    ns: dict[str, str],
) -> None:
    """Number formats of the value ``axes`` ("v", "v2" and a scatter chart's "c").

    ``series`` pairs each ``c:ser`` with whether it is on the secondary axes.
    """
    epoch = root.find("c:date1904", ns)
    date1904 = epoch is not None and epoch.get("val", "1") in ("1", "true")
    for key, axis in axes.items():
        first = next((ser for ser, second in series if second == (key == "v2")), None)
        points = None
        if first is not None:
            for tag in ("c:xVal",) if key == "c" else ("c:val", "c:yVal"):
                points = first.find(tag, ns) if points is None else points
        look = read_value_format(axis, points, ns, date1904=date1904)
        if look:
            ax_styles.setdefault(key, {}).update(look)


def _series_number(ser: ET.Element, ns: dict[str, str], default: int) -> int:
    """The number (``c:idx``) a series has in its chart, by which Office colours it."""
    el = ser.find("c:idx", ns)
    try:
        return max(0, int(el.get("val", ""))) if el is not None else default
    except ValueError:
        logger.debug("Ignoring malformed chart series index %r", el.get("val"))
        return default


def _secondary_axis_look(
    axis: ET.Element | None, ns: dict[str, str], theme: dict[str, str] | None
) -> dict[str, Any]:
    """What the secondary value axis states about its labels: "delete", "sz" and "color"."""
    look: dict[str, Any] = {}
    if axis is None:
        return look
    hidden = axis.find("c:delete", ns)
    if hidden is not None and hidden.get("val", "1") in ("1", "true"):
        look["delete"] = True
    size = _text_size(axis, ns)
    if size is not None:
        look["sz"] = size
    text = axis.find("c:txPr//a:defRPr/a:solidFill", ns)
    spec = _color_of(text, ns, theme) if text is not None else None
    if spec is not None:
        look["color"] = spec["c"]
    return look


def _wall_fill(
    sp_pr: ET.Element | None, ns: dict[str, str], theme: dict[str, str]
) -> dict[str, Any] | None:
    """Fill of a 3-D chart's wall or floor; None leaves it automatic."""
    if sp_pr is None:
        return None
    if sp_pr.find("a:noFill", ns) is not None:
        return {"t": "none"}
    return _parse_sp_fill_spec(sp_pr, ns, theme)


def _ax_pos(axis: ET.Element, ns: dict[str, str]) -> str:
    pos = axis.find("c:axPos", ns)
    return str(pos.get("val", "")) if pos is not None else ""


def _text_size(el: ET.Element, ns: dict[str, str]) -> float | None:
    """Text size in points an axis or legend states for itself (``c:txPr``), or None."""
    rpr = el.find("c:txPr//a:defRPr", ns)
    raw = rpr.get("sz") if rpr is not None else None
    try:
        return max(1.0, int(raw) / 100.0) if raw else None
    except ValueError:
        logger.debug("Ignoring malformed chart text size %r", raw)
        return None


def _read_axis_bounds(
    axis: ET.Element | None, key: str, ns: dict[str, str], ax_styles: dict[str, Any]
) -> None:
    """Fixed minimum, maximum and major unit of a value axis into ``ax_styles[key]``."""
    if axis is None:
        return
    for name, path in (
        ("min", "c:scaling/c:min"),
        ("max", "c:scaling/c:max"),
        ("major", "c:majorUnit"),
    ):
        node = axis.find(path, ns)
        if node is None:
            continue
        try:
            value = float(node.get("val", ""))
        except ValueError:
            logger.debug("Ignoring malformed axis %s %r", name, node.get("val"))
            continue
        if not math.isfinite(value):
            continue
        ax_styles.setdefault(key, {})[name] = value


def _read_axis_text(
    axis: ET.Element | None,
    key: str,
    ns: dict[str, str],
    theme: dict[str, str] | None,
    ax_styles: dict[str, Any],
) -> None:
    """Label size and title of one axis into ``ax_styles[key]`` (see ``axis_titles``)."""
    if axis is None:
        return
    size = _text_size(axis, ns)
    if size is not None:
        ax_styles.setdefault(key, {})["sz"] = size
    title = axis.find("c:title", ns)
    if title is None:
        return
    text = "\n".join(
        "".join(t.text or "" for t in p.findall(".//a:t", ns)) for p in title.findall(".//a:p", ns)
    ).strip()
    text = text or (title.findtext("c:tx//c:v", "", ns) or "")
    if not text:
        if title.find("c:tx", ns) is not None:
            return  # a text that was written and is empty: nothing is shown (#1409)
        text = safe_tr("坐标轴标题")
    props = _title_text_props(title, ns, theme)
    rprs = [*title.findall(".//a:r/a:rPr", ns), *title.findall(".//a:defRPr", ns)]
    if next((r.get("cap") for r in rprs if r.get("cap") is not None), None) == "all":
        text = text.upper()
    body = next(iter(title.findall(".//a:bodyPr", ns)), None)
    rot = body.get("rot") if body is not None else None
    if rot == "0" or (key == "s" and rot is None):
        props["flat"] = True
    if body is not None and body.get("vert") in STACKED:
        props["vert"] = body.get("vert")  # upright letters, one below the other
    entry = ax_styles.setdefault(key, {})
    entry["title"] = text
    entry["titleTx"] = props


def _read_tick_marks(
    plot_elem: Any, ns: dict[str, str], ax_styles: dict[str, Any], *, xy: bool
) -> None:
    """Record each axis's ``c:majorTickMark`` (out, in, cross or none) as its "tick",
    and a hidden axis (``c:delete``) as "delete".

    In a scatter or bubble chart both axes are value axes; the one along the bottom
    (or top) is the X axis, stored under "c" like a category axis.
    """
    seen: set[str] = set()
    for ax_el in plot_elem:
        tag = ax_el.tag.rsplit("}", 1)[-1]
        if tag == "serAx":  # the depth axis of a 3-D chart: "s" is there when the file has one
            gone = ax_el.find("c:delete", ns)
            gone_now = gone is not None and gone.get("val", "1") in ("1", "true")
            ax_styles["s"] = {"delete": True} if gone_now else {}
            continue
        if tag not in ("catAx", "valAx", "dateAx"):
            continue
        pos_el = ax_el.find("c:axPos", ns)
        pos = pos_el.get("val", "l") if pos_el is not None else "l"
        key = "c" if tag != "valAx" or (xy and pos in ("b", "t")) else "v"
        hidden = ax_el.find("c:delete", ns)
        crosses = ax_el.find("c:crosses", ns)
        # Crossing at the last of reversed categories puts it at the bottom again.
        at_end = crosses is not None and crosses.get("val") == "max"
        if key == "v" and key not in seen and pos == "t" and not at_end:
            ax_styles.setdefault(key, {})["pos"] = pos  # above the bars, not below them
        # The first axis of each kind is the primary one; a secondary one is often hidden.
        if key not in seen and hidden is not None and hidden.get("val", "1") in ("1", "true"):
            ax_styles.setdefault(key, {})["delete"] = True
        seen.add(key)
        tick_el = ax_el.find("c:majorTickMark", ns)
        if tick_el is not None:
            ax_styles.setdefault(key, {}).setdefault("tick", tick_el.get("val", "cross"))


def create_embedded_workbook(chart: ChartData) -> bytes:
    """Generate a minimal valid XLSX workbook byte string reflecting chart data."""
    bio = io.BytesIO()
    with zipfile.ZipFile(bio, "w", zipfile.ZIP_DEFLATED) as z:
        # [Content_Types].xml
        ct_rels = (
            '<Default Extension="rels" '
            'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        )
        ct_wb = (
            '<Override PartName="/xl/workbook.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        )
        ct_ws = (
            '<Override PartName="/xl/worksheets/sheet1.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        )
        z.writestr(
            "[Content_Types].xml",
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            f'{ct_rels}<Default Extension="xml" ContentType="application/xml"/>'
            f"{ct_wb}{ct_ws}</Types>",
        )
        # _rels/.rels
        rel_office = (
            '<Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/'
            'relationships/officeDocument" '
            'Target="xl/workbook.xml"/>'
        )
        z.writestr(
            "_rels/.rels",
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f"{rel_office}</Relationships>",
        )
        # xl/_rels/workbook.xml.rels
        rel_ws = (
            '<Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
            'Target="worksheets/sheet1.xml"/>'
        )
        z.writestr(
            "xl/_rels/workbook.xml.rels",
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f"{rel_ws}</Relationships>",
        )
        # xl/workbook.xml
        z.writestr(
            "xl/workbook.xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<sheets><sheet name="Sheet1" sheetId="1" r:id="rId1"/></sheets>'
            "</workbook>",
        )
        # xl/worksheets/sheet1.xml
        cats = chart.cats or []
        series = chart.series or []

        # Row 1: Header (Empty A1, Category names in B1, C1...)
        rows_xml: list[str] = []
        r1_cells = ['<c r="A1" t="s"><v>0</v></c>']
        for ci, cat in enumerate(cats):
            col_letter = chr(ord("B") + ci)
            escaped = html.escape(cat)
            r1_cells.append(f'<c r="{col_letter}1" t="inlineStr"><is><t>{escaped}</t></is></c>')
        rows_xml.append(f'<row r="1">{"".join(r1_cells)}</row>')

        # Subsequent rows for each series
        for si, s in enumerate(series):
            r_idx = si + 2
            s_name = html.escape(s.name or f"Series {si + 1}")
            r_cells = [f'<c r="A{r_idx}" t="inlineStr"><is><t>{s_name}</t></is></c>']
            for ci, val in enumerate(s.vals):
                if math.isnan(val):
                    continue  # a blank cell
                col_letter = chr(ord("B") + ci)
                r_cells.append(f'<c r="{col_letter}{r_idx}"><v>{val}</v></c>')
            rows_xml.append(f'<row r="{r_idx}">{"".join(r_cells)}</row>')

        sheet_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            f"<sheetData>{''.join(rows_xml)}</sheetData>"
            "</worksheet>"
        )
        z.writestr("xl/worksheets/sheet1.xml", sheet_xml)

    return bio.getvalue()
