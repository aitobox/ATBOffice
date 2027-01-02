# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""DrawingML chart data models, type definitions, and default palettes."""

from __future__ import annotations

import copy
import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

CH_PALETTE = [
    "#4F81BD",
    "#C0504D",
    "#9BBB59",
    "#8064A2",
    "#4BACC6",
    "#F79646",
    "#4472C4",
    "#ED7D31",
    "#A5A5A5",
    "#FFC000",
    "#5B9BD5",
    "#70AD47",
]

# 17 DrawingML chart types
CH_KINDS: list[tuple[str, str]] = [
    ("col", "Clustered Column"),
    ("colStacked", "Stacked Column"),
    ("colPct", "100% Stacked Column"),
    ("bar", "Clustered Bar"),
    ("barStacked", "Stacked Bar"),
    ("barPct", "100% Stacked Bar"),
    ("line", "Line"),
    ("lineMarkers", "Line with Markers"),
    ("area", "Area"),
    ("areaStacked", "Stacked Area"),
    ("areaPct", "100% Stacked Area"),
    ("pie", "Pie"),
    ("doughnut", "Doughnut"),
    ("scatter", "XY (Scatter)"),
    ("bubble", "Bubble"),
    ("radar", "Radar"),
    ("radarFilled", "Filled Radar"),
]


# The numbers and the modes of a ``c:manualLayout``, see ``box_layout``
LAYOUT_NUMBERS = ("x", "y", "w", "h")
LAYOUT_MODES = tuple(f"{name}Mode" for name in LAYOUT_NUMBERS)


def clean_layout(value: Any) -> dict[str, Any] | None:
    """The usable part of a place; None without any."""
    if not isinstance(value, Mapping):
        return None
    out: dict[str, Any] = {m: value[m] for m in LAYOUT_MODES if value.get(m) in ("edge", "factor")}
    found = False
    for name in LAYOUT_NUMBERS:
        try:
            number = float(value[name])
        except (KeyError, TypeError, ValueError):
            continue
        if math.isfinite(number):
            out[name] = number
            found = True
    if found and value.get("overlay"):
        out["overlay"] = True
    return out if found else None


@dataclass
class SeriesData:
    """Represents a single data series in a chart."""

    name: str = ""
    # ``nan`` is a blank point (None in the dictionary)
    vals: list[float] = field(default_factory=list)
    color: str = ""
    xs: list[float] = field(default_factory=list)
    sizes: list[float] = field(default_factory=list)
    fill: dict[str, Any] | None = None
    line: dict[str, Any] | None = None
    marker: dict[str, Any] | None = None
    lbl: dict[str, Any] | None = None
    smooth: bool = False
    overlay: bool = False
    expl: float = 0.0
    # Fills of single points (c:dPt) by point index: "#RRGGBB", or "#AARRGGBB" (as Qt reads
    # it) where the fill is see-through
    point_colors: dict[int, str] = field(default_factory=dict)
    # Outline of the bars or columns: colour ``c``, opacity ``a``, width ``w`` in points and
    # ``dash``, or {"t": "none"}. ``line`` is the line of a line chart, which must not get
    # the outline when the chart is made another type.
    border: dict[str, Any] | None = None
    bubble3d: bool = False  # the bubbles look like balls (c:bubble3D)
    # Trendline (c:trendline type: "linear", "exp", "log", "poly", "power", "movingAvg")
    trend: str = ""
    # Error bars: {"type": "stdErr" | "percentage" | "stdDev" | "fixedVal", "val": number}
    err: dict[str, Any] | None = None
    secondary: bool = False  # on the secondary axis (combo charts)
    # Type of the series in a combo chart, see ``plot_kind``; "" is the usual combination
    # of columns on the primary and lines on the secondary axis
    plot: str = ""
    # For painting only: the blank points, which have 0 in ``vals`` and are not drawn, and
    # those of them that a line runs across (see ``blanks`` and ``date_axis``)
    gaps: frozenset[int] = field(default=frozenset(), compare=False)
    bridged: frozenset[int] = field(default=frozenset(), compare=False)

    def shown_vals(self) -> list[float]:
        """The values without the blanks."""
        return [v for i, v in enumerate(self.vals) if i not in self.gaps]

    def plot_kind(self) -> str:
        """How a combo chart draws the series: "col", "area", either one "Stacked" or
        "Pct", or "line"."""
        return self.plot or ("line" if self.secondary else "col")

    def fill_alpha(self) -> float:
        """Opacity the file gives the fill of an area series, 1.0 when it gives none."""
        alpha = (self.fill or {}).get("a", 1.0)
        return max(0.0, min(1.0, float(alpha))) if isinstance(alpha, (int, float)) else 1.0

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "name": self.name,
            "vals": [None if math.isnan(v) else v for v in self.vals],
        }
        if self.color:
            d["color"] = self.color
        if self.xs:
            d["xs"] = list(self.xs)
        if self.sizes:
            d["sizes"] = list(self.sizes)
        if self.fill:
            d["fill"] = copy.deepcopy(self.fill)
        if self.line:
            d["line"] = copy.deepcopy(self.line)
        if self.marker:
            d["marker"] = copy.deepcopy(self.marker)
        if self.lbl:
            d["lbl"] = copy.deepcopy(self.lbl)
        if self.smooth:
            d["smooth"] = True
        if self.overlay:
            d["overlay"] = True
        if self.expl:
            d["expl"] = self.expl
        if self.secondary:
            d["secondary"] = True
        if self.plot:
            d["plot"] = self.plot
        if self.trend:
            d["trend"] = self.trend
        if self.err:
            d["err"] = dict(self.err)
        if self.point_colors:
            d["pointColors"] = {str(i): c for i, c in self.point_colors.items()}
        if self.border:
            d["border"] = dict(self.border)
        if self.bubble3d:
            d["bubble3d"] = True
        return d

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SeriesData:
        return cls(
            name=str(data.get("name", "")),
            vals=[math.nan if v is None else float(v) for v in data.get("vals", [])],
            color=str(data.get("color", "")),
            xs=[float(x) for x in data.get("xs", []) if x is not None],
            sizes=[float(s) for s in data.get("sizes", []) if s is not None],
            fill=copy.deepcopy(data.get("fill")),
            line=copy.deepcopy(data.get("line")),
            marker=copy.deepcopy(data.get("marker")),
            lbl=copy.deepcopy(data.get("lbl")),
            smooth=bool(data.get("smooth", False)),
            overlay=bool(data.get("overlay", False)),
            expl=float(data.get("expl", 0.0)),
            secondary=bool(data.get("secondary", False)),
            plot=str(data.get("plot", "") or ""),
            trend=str(data.get("trend", "") or ""),
            err=dict(data["err"]) if data.get("err") else None,
            point_colors={int(i): str(c) for i, c in (data.get("pointColors") or {}).items()},
            border=dict(data["border"]) if data.get("border") else None,
            bubble3d=bool(data.get("bubble3d", False)),
        )


#: The area charts that can be drawn in 3-D (#1323).
STACKED_AREAS = ("areaStacked", "areaPct")


def view3d_after(view3d: Any, old_kind: str, new_kind: str) -> Any:
    """The 3-D view of a chart made another type: that of a pie suits no other chart.

    Stacked areas neither take over that of columns nor pass theirs on: Office's plain types
    are flat.
    """
    if old_kind == "pie" and new_kind != "pie":
        return None
    return view3d if (old_kind in STACKED_AREAS) == (new_kind in STACKED_AREAS) else None


# What Office 2007-2010 gives a chart title no size is stated for, in points.
DEFAULT_TITLE_SIZE = 18.0


def safe_size(value: Any) -> float | None:
    """A text size in points, or None when ``value`` is not a usable one."""
    try:
        size = float(value)
    except (TypeError, ValueError):
        return None
    return size if math.isfinite(size) and size > 0.0 else None


def _percent(value: Any, low: float, high: float) -> float | None:
    """``value`` as a number within what the file format allows; None stays None."""
    return None if value is None else max(low, min(high, float(value)))


@dataclass
class ChartData:
    """Universal DrawingML chart model."""

    v: int = 2
    kind: str = "col"
    title: str = ""
    title_tx: dict[str, Any] = field(default_factory=dict)
    legend: str = "r"  # "r", "b", "t", "l", "none"
    grid_y: bool = True
    grid_x: bool = False  # upright gridlines of a scatter or bubble chart
    labels: bool = False
    cats: list[str] = field(default_factory=list)
    # Outer levels of a multi-level category axis, innermost first: each level lists
    # (first category index, label) per group, e.g. a year over twelve months.
    cat_groups: list[list[tuple[int, str]]] = field(default_factory=list)
    series: list[SeriesData] = field(default_factory=list)
    ax: dict[str, Any] = field(default_factory=dict)
    # Text size in points, for all text without a size of its own; ``fsz_own`` says the
    # chart states it (``c:chartSpace/c:txPr``) and it is not Office's default.
    fsz: float = 10.0
    fsz_own: bool = False
    bg: dict[str, Any] | None = None
    plot_bg: dict[str, Any] | None = None
    # The outline of the plot area, like ``border``; None: no line (#1271)
    plot_border: dict[str, Any] | None = None
    border: dict[str, Any] | None = None
    # The boxes around the title and the legend, like ``bg`` and ``border``; None: no box
    title_bg: dict[str, Any] | None = None
    title_border: dict[str, Any] | None = None
    legend_bg: dict[str, Any] | None = None
    legend_border: dict[str, Any] | None = None
    # Where the title and the legend stand when placed by hand, see ``box_layout``;
    # None: where the chart puts them
    title_layout: dict[str, Any] | None = None
    legend_layout: dict[str, Any] | None = None
    # Shadows of the title's and the legend's box and of the chart area, see ``box_shadow``.
    # That of the chart area lies outside the chart; it is kept for the file, not painted.
    title_shadow: dict[str, Any] | None = None
    legend_shadow: dict[str, Any] | None = None
    shadow: dict[str, Any] | None = None
    rounded_corners: bool = False  # of the chart area (``c:roundedCorners``)
    pie_colors: list[str] = field(default_factory=list)
    embedded_workbook: bytes | None = None
    # 3-D view of a bar3DChart or pie3DChart: {"rotX", "rotY", "depth", "deep"}; None for 2-D
    view3d: dict[str, Any] | None = None
    # Fills of a 3-D chart's walls and floor ({"c": colour} or {"t": "none"}); None: automatic
    wall: dict[str, Any] | None = None
    floor: dict[str, Any] | None = None
    # Data label text: "" / "value" (numbers), "series", "category", "percent",
    # or several joined by "+"
    lbl_kind: str = ""
    # Data table under the plot area (Chart Options > Data Table)
    data_table: bool = False
    data_table_keys: bool = False  # colour keys before the series names
    # Lines and bars that join the series of a line chart at each category: from the
    # highest point down to the axis (area charts too), between the highest and lowest,
    # and between the first and last series
    drop_lines: bool = False
    high_low_lines: bool = False
    up_down_bars: bool = False
    # Column shape of the cone / cylinder / pyramid chart types ("box" otherwise)
    bar_shape: str = "box"
    # Flat bars and columns: the space between categories (``c:gapWidth``) and how far the
    # bars of one category overlap (``c:overlap``), in percent of a bar; None: not stated
    gap_width: float | None = None
    overlap: float | None = None
    # Shapes drawn on the chart, see ``user_shapes``; None: none
    user_shapes: dict[str, Any] | None = None
    # The hole of a doughnut chart (``c:holeSize``), in percent of its width
    hole_size: float = 50.0
    # How blank points are drawn (``c:dispBlanksAs``): "gap", "span" or "zero"
    blanks: str = "gap"

    def title_size(self) -> float:
        """The title's size in points: its own, 120% of the size the chart states for all
        its text, or Office's 18 where the file states neither."""
        own = safe_size(self.title_tx.get("sz"))
        if own is not None:
            return own
        return self.fsz * 1.2 if self.fsz_own else DEFAULT_TITLE_SIZE

    def joined_plot(self) -> tuple[bool, str] | None:
        """``(secondary, plot kind)`` of the combo's series that drop lines, high-low lines
        and up/down bars belong to: the first lines, else the first areas."""
        keys = [(s.secondary, s.plot_kind()) for s in self.series]
        for family in ("line", "area"):
            for key in keys:
                if key[1].startswith(family):
                    return key
        return None

    @classmethod
    def create_sample(cls, kind: str = "col") -> ChartData:
        """Create a standard default chart with 4 categories and 3 series."""
        cats = ["1st Qtr", "2nd Qtr", "3rd Qtr", "4th Qtr"]
        series = [
            SeriesData(name="East", vals=[20.4, 27.4, 90.0, 20.4], color=CH_PALETTE[0]),
            SeriesData(name="West", vals=[30.6, 38.6, 34.6, 31.6], color=CH_PALETTE[1]),
            SeriesData(name="North", vals=[45.9, 46.9, 45.0, 43.9], color=CH_PALETTE[2]),
        ]
        return cls(
            v=2,
            kind=kind,
            title="",
            legend="r",
            grid_y=True,
            labels=False,
            cats=cats,
            series=series,
            ax={
                "c": {"tick": "out", "rev": False},
                "v": {"grid": {"c": "#D9D9D9", "w": 0.75}},
            },
        )

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "v": self.v,
            "kind": self.kind,
            "title": self.title,
            "legend": self.legend,
            "gridY": self.grid_y,
            "labels": self.labels,
            "cats": list(self.cats),
            "series": [s.to_dict() for s in self.series],
            "fsz": self.fsz,
        }
        if self.fsz_own:
            d["fszOwn"] = True
        if self.title_tx:
            d["titleTx"] = copy.deepcopy(self.title_tx)
        if self.ax:
            d["ax"] = copy.deepcopy(self.ax)
        if self.bg:
            d["bg"] = copy.deepcopy(self.bg)
        if self.plot_bg:
            d["plotBg"] = copy.deepcopy(self.plot_bg)
        if self.plot_border:
            d["plotBorder"] = copy.deepcopy(self.plot_border)
        if self.border:
            d["border"] = copy.deepcopy(self.border)
        if self.title_bg:
            d["titleBg"] = copy.deepcopy(self.title_bg)
        if self.title_border:
            d["titleBorder"] = copy.deepcopy(self.title_border)
        if self.legend_bg:
            d["legendBg"] = copy.deepcopy(self.legend_bg)
        if self.legend_border:
            d["legendBorder"] = copy.deepcopy(self.legend_border)
        if self.title_layout:
            d["titleLayout"] = dict(self.title_layout)
        if self.legend_layout:
            d["legendLayout"] = dict(self.legend_layout)
        if self.title_shadow:
            d["titleShadow"] = dict(self.title_shadow)
        if self.legend_shadow:
            d["legendShadow"] = dict(self.legend_shadow)
        if self.shadow:
            d["shadow"] = dict(self.shadow)
        if self.rounded_corners:
            d["roundedCorners"] = True
        if self.grid_x:
            d["gridX"] = True
        if self.pie_colors:
            d["pieColors"] = list(self.pie_colors)
        if self.embedded_workbook:
            d["embedded_workbook"] = self.embedded_workbook
        if self.view3d:
            d["view3D"] = dict(self.view3d)
        if self.wall:
            d["wall"] = dict(self.wall)
        if self.floor:
            d["floor"] = dict(self.floor)
        if self.lbl_kind:
            d["lblKind"] = self.lbl_kind
        if self.data_table:
            d["dataTable"] = True
        if self.data_table_keys:
            d["dataTableKeys"] = True
        if self.drop_lines:
            d["dropLines"] = True
        if self.high_low_lines:
            d["hiLowLines"] = True
        if self.up_down_bars:
            d["upDownBars"] = True
        if self.bar_shape != "box":
            d["barShape"] = self.bar_shape
        if self.gap_width is not None:
            d["gapWidth"] = self.gap_width
        if self.overlap is not None:
            d["overlap"] = self.overlap
        if self.user_shapes:
            d["userShapes"] = copy.deepcopy(self.user_shapes)
        if self.hole_size != 50.0:
            d["holeSize"] = self.hole_size
        if self.blanks != "gap":
            d["blanks"] = self.blanks
        if self.cat_groups:
            d["catGroups"] = [[[i, label] for i, label in level] for level in self.cat_groups]
        return d

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> ChartData:
        if not data:
            return cls.create_sample()
        raw_series = data.get("series", [])
        series = [SeriesData.from_dict(s) for s in raw_series]
        return cls(
            v=int(data.get("v", 2)),
            kind=str(data.get("kind", "col")),
            title=str(data.get("title", "")),
            title_tx=dict(data.get("titleTx", {})),
            legend=str(data.get("legend", "r")),
            grid_y=bool(data.get("gridY", True)),
            grid_x=bool(data.get("gridX", False)),
            labels=bool(data.get("labels", False)),
            cats=[str(c) for c in data.get("cats", [])],
            series=series,
            ax=dict(data.get("ax", {})),
            fsz=safe_size(data.get("fsz")) or 10.0,
            fsz_own=bool(data.get("fszOwn", False)),
            bg=copy.deepcopy(data.get("bg")),
            plot_bg=copy.deepcopy(data.get("plotBg")),
            plot_border=copy.deepcopy(data.get("plotBorder")),
            border=copy.deepcopy(data.get("border")),
            title_bg=copy.deepcopy(data.get("titleBg")),
            title_border=copy.deepcopy(data.get("titleBorder")),
            legend_bg=copy.deepcopy(data.get("legendBg")),
            legend_border=copy.deepcopy(data.get("legendBorder")),
            title_layout=clean_layout(data.get("titleLayout")),
            legend_layout=clean_layout(data.get("legendLayout")),
            title_shadow=copy.deepcopy(data.get("titleShadow")) or None,
            legend_shadow=copy.deepcopy(data.get("legendShadow")) or None,
            shadow=copy.deepcopy(data.get("shadow")) or None,
            rounded_corners=bool(data.get("roundedCorners", False)),
            pie_colors=list(data.get("pieColors", [])),
            embedded_workbook=data.get("embedded_workbook"),
            view3d=dict(data["view3D"]) if data.get("view3D") else None,
            wall=dict(data["wall"]) if data.get("wall") else None,
            floor=dict(data["floor"]) if data.get("floor") else None,
            lbl_kind=str(data.get("lblKind", "") or ""),
            data_table=bool(data.get("dataTable", False)),
            data_table_keys=bool(data.get("dataTableKeys", False)),
            drop_lines=bool(data.get("dropLines", False)),
            high_low_lines=bool(data.get("hiLowLines", False)),
            up_down_bars=bool(data.get("upDownBars", False)),
            bar_shape=str(data.get("barShape", "box")),
            gap_width=_percent(data.get("gapWidth"), 0.0, 500.0),
            overlap=_percent(data.get("overlap"), -100.0, 100.0),
            user_shapes=copy.deepcopy(data.get("userShapes")) or None,
            hole_size=_percent(data.get("holeSize"), 1.0, 90.0) or 50.0,
            blanks=str(data.get("blanks") or "gap"),
            cat_groups=[
                [(int(i), str(label)) for i, label in level]
                for level in data.get("catGroups", []) or []
            ],
        )
