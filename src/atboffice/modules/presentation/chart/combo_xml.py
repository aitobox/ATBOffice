# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Charts that mix chart types in one plot area: columns, areas and lines (#1082).

Each type is a ``c:*Chart`` group of its own in ``c:plotArea``. The model keeps the series
of all of them in file order; a series knows its type by :meth:`SeriesData.plot_kind` and
whether it is drawn against the secondary axes by ``secondary``.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any

from atboffice.modules.presentation.chart.model import SeriesData

_NS = {
    "c": "http://schemas.openxmlformats.org/drawingml/2006/chart",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
}
_FAMILY = {"barChart": "col", "bar3DChart": "col", "areaChart": "area", "lineChart": "line"}
_SUFFIX = {"stacked": "Stacked", "percentStacked": "Pct"}

#: Axis ids of a written chart: (category, value) of the primary and secondary axes.
PRIMARY_AXES = (50010001, 50010002)
SECONDARY_AXES = (50010003, 50010004)


def _tag(el: Any) -> str:
    return str(el.tag).rsplit("}", 1)[-1]


def _val(parent: Any, path: str, default: str = "") -> str:
    el = parent.find(path, _NS)
    return str(el.get("val", default)) if el is not None else default


def group_kind(group: Any) -> str:
    """Kind of the series of a ``c:*Chart`` element that can be part of a mixed chart.

    One of "col", "colStacked", "colPct", "area", "areaStacked", "areaPct" and "line";
    "" for any other chart type.
    """
    family = _FAMILY.get(_tag(group), "")
    if family == "line":
        return family
    if not family or (family == "col" and _val(group, "c:barDir", "col") == "bar"):
        return ""
    return family + _SUFFIX.get(_val(group, "c:grouping"), "")


def modelled_groups(plot: Any) -> list[Any]:
    """The chart type elements of a plot area whose series the model holds, in file order.

    More than one only for a chart that mixes columns, areas and lines; of any other
    mixture the first type alone is read.
    """
    groups = [el for el in plot if _tag(el).endswith("Chart")]
    if len(groups) > 1 and group_kind(groups[0]):
        return [g for g in groups if group_kind(g)]
    return groups[:1]


def _axis_ids(group: Any) -> set[str]:
    return {str(el.get("val")) for el in group.findall("c:axId", _NS)}


def secondary_groups(plot: Any, groups: Sequence[Any]) -> list[bool]:
    """Whether each group is drawn against the secondary axes.

    The first value axis of the plot area is the primary one. Lines over columns count as
    secondary when the file does not say which axes they use.
    """
    first_axis = _val(plot, "c:valAx/c:axId")
    primary = next((g for g in groups if first_axis in _axis_ids(g)), groups[0])
    shared = _axis_ids(primary)
    out = []
    for group in groups:
        ids = _axis_ids(group)
        if ids and shared:
            out.append(group is not primary and not ids & shared)
        else:
            out.append(group_kind(group) == "line" and group_kind(primary).startswith("col"))
    return out


def stored_plot(kind: str, secondary: bool) -> str:
    """``SeriesData.plot`` for a series of ``kind``; "" for what the model assumes anyway."""
    return "" if kind == ("line" if secondary else "col") else kind


def secondary_value_axis(plot: Any, groups: Sequence[Any], secondary: Sequence[bool]) -> Any:
    """The ``c:valAx`` of the secondary groups, or None."""
    ids: set[str] = set()
    for group, second in zip(groups, secondary, strict=True):
        if second:
            ids |= _axis_ids(group)
    return next((ax for ax in plot.findall("c:valAx", _NS) if _val(ax, "c:axId") in ids), None)


def plain_line_group(group: Any) -> bool:
    """Whether the lines of a group have no markers unless a series names its own."""
    marker = group.find("c:marker", _NS)
    shown = marker is not None and marker.get("val", "1") in ("1", "true")
    return group_kind(group) == "line" and not shown


def line_props_xml(s: SeriesData) -> str:
    """``c:spPr`` of a line series: its colour and width belong to the outline."""
    spec = s.line or {}
    if spec.get("type") == "none":
        return "<c:spPr><a:ln><a:noFill/></a:ln></c:spPr>"
    if not s.color:
        return ""
    width = f' w="{round(float(spec["w"]) * 9525)}"' if spec.get("w") else ""
    fill = f'<a:solidFill><a:srgbClr val="{s.color.lstrip("#")}"/></a:solidFill>'
    return f"<c:spPr><a:ln{width}>{fill}</a:ln></c:spPr>"


def _group_xml(
    kind: str, series: str, spacing: tuple[str, str], axes: tuple[int, int], joins: str
) -> str:
    ids = "".join(f'<c:axId val="{i}"/>' for i in axes)
    if kind == "line":
        return (
            f'<c:lineChart><c:grouping val="standard"/>{series}{joins}<c:marker val="1"/>{ids}'
            "</c:lineChart>"
        )
    grouping = next((g for g, end in _SUFFIX.items() if kind.endswith(end)), "")
    if kind.startswith("area"):
        grouping = grouping or "standard"
        return f'<c:areaChart><c:grouping val="{grouping}"/>{series}{joins}{ids}</c:areaChart>'
    gap = spacing[1] if grouping else spacing[0]
    grouping = grouping or "clustered"
    return (
        f'<c:barChart><c:barDir val="col"/><c:grouping val="{grouping}"/>{series}{gap}{ids}'
        "</c:barChart>"
    )


def combo_plot_xml(
    series: Sequence[SeriesData],
    ser_xmls: Iterable[str],
    spacing: tuple[str, str],
    *,
    secondary_deleted: bool = False,
    joins: tuple[tuple[bool, str] | None, str] = (None, ""),
    secondary_format: str = "",
) -> tuple[str, str]:
    """The chart groups of a mixed chart and its secondary axes ("" without any).

    ``spacing`` is the gap and overlap markup of side by side and of stacked columns, and
    ``joins`` the group that has drop lines and the like with their markup.
    ``secondary_format`` is the ``c:numFmt`` of the secondary value axis.
    """
    # Without a series on the primary axes, the only axes in use are the primary ones.
    any_primary = any(not s.secondary for s in series)
    groups: dict[tuple[bool, str], str] = {}
    for s, xml in zip(series, ser_xmls, strict=True):
        key = (s.secondary, s.plot_kind())
        groups[key] = groups.get(key, "") + xml
    if not groups:  # a plot area needs a chart type, even an empty one
        groups[False, "col"] = ""
    plot = "".join(
        _group_xml(
            kind,
            groups[second, kind],
            spacing,
            SECONDARY_AXES if second and any_primary else PRIMARY_AXES,
            joins[1] if joins[0] == (second, kind) else "",
        )
        for second, kind in sorted(groups, key=lambda key: key[0])
    )
    if not any_primary or not any(second for second, _kind in groups):
        return plot, ""
    cat, val = SECONDARY_AXES
    return plot, (
        f'<c:catAx><c:axId val="{cat}"/><c:scaling><c:orientation val="minMax"/>'
        f'</c:scaling><c:delete val="1"/><c:axPos val="b"/><c:crossAx val="{val}"/>'
        f'</c:catAx><c:valAx><c:axId val="{val}"/><c:scaling>'
        f'<c:orientation val="minMax"/></c:scaling><c:delete val="{int(secondary_deleted)}"/>'
        f'<c:axPos val="r"/>{secondary_format}<c:crossAx val="{cat}"/>'
        '<c:crosses val="max"/></c:valAx>'
    )
