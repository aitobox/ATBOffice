# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``ledger.chart.format``: Chart Tools > Layout and Design settings (#852)."""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass
from typing import Any

from atboffice.control.commands import ERROR_INVALID_PARAMS, CommandError, CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.core.i18n import safe_tr
from atboffice.drawing.object_styles import EFFECTS, NO_SHADOW
from atboffice.modules.presentation.chart.analysis_xml import can_analyse
from atboffice.modules.presentation.chart.model import ChartData
from atboffice.modules.presentation.chart.series_lines import AREA_KINDS, LINE_KINDS
from atboffice.modules.presentation.chart.title_effects import title_effects
from atboffice.modules.spreadsheet.commands._common import ledger, sheet_of
from atboffice.modules.spreadsheet.commands.drawings import _drawing, _record
from atboffice.modules.spreadsheet.commands.object_style import MAX_LINE_WIDTH, styled_letters
from atboffice.modules.spreadsheet.commands.protection import check_sheet, check_workbook_structure
from atboffice.modules.spreadsheet.commands.session import SPREADSHEET

_COLOR = re.compile(r"#[0-9A-Fa-f]{6}")
LEGENDS = ("r", "l", "t", "b", "none")

#: Quick Layouts: number -> settings of :class:`ChartFormatParams`.
LAYOUTS: dict[int, dict[str, Any]] = {
    1: {"legend": "r", "labels": False, "gridlines": True, "vertical_axis": True},
    2: {"legend": "t", "labels": True, "gridlines": False, "vertical_axis": False},
    3: {"legend": "b", "labels": False, "gridlines": True, "vertical_axis": True},
    4: {"legend": "b", "labels": True, "gridlines": False, "vertical_axis": True},
    5: {"legend": "none", "labels": True, "gridlines": True, "vertical_axis": True},
}


@dataclass
class ChartFormatParams:
    """Settings of one chart. A setting left as None stays as it is.

    Attributes:
        object_id: The chart's id on its sheet.
        layout: Quick Layout, 1 to 5; the settings below are applied after it.
        horizontal_axis: Show the category axis.
        vertical_axis: Show the value axis.
        gridlines: Show the major gridlines of the value axis.
        labels: Show data labels.
        legend: ``r``, ``l``, ``t``, ``b`` or ``none``.
        plot_fill: Plot area colour ``#RRGGBB``, or ``none``.
        chart_fill: Chart area colour ``#RRGGBB``, or ``none``.
        rotation_x: 3-D charts: tilt in degrees, -90 to 90.
        rotation_y: 3-D charts: turn in degrees, 0 to 360.
        trendline: Trendline of every series: ``linear``, ``exponential``, ``logarithmic``,
            ``polynomial``, ``power``, ``moving_average``, or ``none``.
        error_bars: Error bars of every series: ``standard_error``, ``percentage`` (5%),
            ``standard_deviation`` (1), or ``none``.
        drop_lines: Line and area charts: lines from the highest points to the axis.
        high_low_lines: Line charts: lines from the highest to the lowest points.
        up_down_bars: Line charts: bars from the first series to the last one.
        wall_fill: 3-D charts: colour of the walls ``#RRGGBB``, ``none``, or ``auto``.
        floor_fill: 3-D charts: colour of the floor ``#RRGGBB``, ``none``, or ``auto``.
        title_line: Outline of the title's letters, ``#RRGGBB`` or ``none``.
        title_line_width: Width of that outline in points.
        title_effect: Shadow or glow of the title, with the names ``ledger.object.style`` has.
        title_reflection: Show a reflection of the title below it.
        reset: Reset to Match Style: drop the colours given to the chart's parts first.
        sheet: Sheet name; the active sheet when omitted.
    """

    object_id: int
    layout: int | None = None
    horizontal_axis: bool | None = None
    vertical_axis: bool | None = None
    gridlines: bool | None = None
    labels: bool | None = None
    legend: str | None = None
    plot_fill: str | None = None
    chart_fill: str | None = None
    rotation_x: int | None = None
    rotation_y: int | None = None
    trendline: str | None = None
    error_bars: str | None = None
    drop_lines: bool | None = None
    high_low_lines: bool | None = None
    up_down_bars: bool | None = None
    wall_fill: str | None = None
    floor_fill: str | None = None
    title_line: str | None = None
    title_line_width: float | None = None
    title_effect: str | None = None
    title_reflection: bool | None = None
    reset: bool = False
    sheet: str | None = None


@dataclass
class MoveChartParams:
    """Move Chart: put a chart on another sheet. It keeps the cells it is drawn from.

    Attributes:
        object_id: The chart's id on its sheet.
        to_sheet: Name of the sheet to move it to; a sheet of that name is made when the
            workbook has none.
        sheet: Sheet the chart is on; the active sheet when omitted.
    """

    object_id: int
    to_sheet: str
    sheet: str | None = None


TRENDLINES = {
    "none": "",
    "linear": "linear",
    "exponential": "exp",
    "logarithmic": "log",
    "polynomial": "poly",
    "power": "power",
    "moving_average": "movingAvg",
}
ERROR_BARS: dict[str, dict[str, Any] | None] = {
    "none": None,
    "standard_error": {"type": "stdErr"},
    "percentage": {"type": "percentage", "val": 5.0},
    "standard_deviation": {"type": "stdDev", "val": 1.0},
}


_SERIES_LINES = {
    "drop_lines": "dropLines",
    "high_low_lines": "hiLowLines",
    "up_down_bars": "upDownBars",
}


def _bad(field: str, value: Any, expected: str) -> CommandError:
    return CommandError(
        ERROR_INVALID_PARAMS, f"{field} must be {expected}, not {value!r}", detail={field: value}
    )


def _needs(message: str, object_id: int) -> CommandError:
    return CommandError(ERROR_INVALID_PARAMS, safe_tr(message), detail={"object_id": object_id})


def _fill(field: str, value: str) -> dict[str, Any]:
    if value == "none":
        return {"t": "none"}
    if not _COLOR.fullmatch(value):
        raise _bad(field, value, "a colour such as '#FFFFFF', or 'none'")
    return {"c": value.upper()}


def _reset(data: dict[str, Any]) -> None:
    from atboffice.modules.presentation.chart.io import WORKSHEET_CHART_BORDER, WORKSHEET_CHART_FILL
    from atboffice.modules.presentation.chart.model import CH_PALETTE

    data.pop("plotBg", None)
    data.pop("plotBorder", None)
    data.pop("pieColors", None)
    data["bg"] = {"c": WORKSHEET_CHART_FILL}
    data["border"] = {"c": WORKSHEET_CHART_BORDER}
    for i, series in enumerate(data.get("series") or []):
        series["color"] = CH_PALETTE[i % len(CH_PALETTE)]


def _axis(data: dict[str, Any], key: str) -> dict[str, Any]:
    return data.setdefault("ax", {}).setdefault(key, {})  # type: ignore[no-any-return]


def _apply(data: dict[str, Any], settings: dict[str, Any]) -> None:
    for name, key in (("horizontal_axis", "c"), ("vertical_axis", "v")):
        if settings.get(name) is not None:
            _axis(data, key)["delete"] = not settings[name]
    if settings.get("gridlines") is not None:
        data["gridY"] = bool(settings["gridlines"])
        if settings["gridlines"]:
            _axis(data, "v").setdefault("grid", {"c": "#D9D9D9", "w": 0.75})
        else:
            _axis(data, "v").pop("grid", None)
    if settings.get("labels") is not None:
        data["labels"] = bool(settings["labels"])
        if data["labels"] and not data.get("lblKind"):
            data["lblKind"] = "value"
    for name, key in _SERIES_LINES.items():
        if settings.get(name) is not None:
            data[key] = bool(settings[name])
    if settings.get("legend") is not None:
        if settings["legend"] != data.get("legend", "r"):
            data.pop("legendLayout", None)  # it stood elsewhere by hand
        data["legend"] = settings["legend"]
    for name, key in (("plot_fill", "plotBg"), ("chart_fill", "bg")):
        if settings.get(name) is not None:
            data[key] = _fill(name, settings[name])
    for name, key in (("wall_fill", "wall"), ("floor_fill", "floor")):
        value = settings.get(name)
        if value == "auto":
            data.pop(key, None)
        elif value is not None:
            data[key] = _fill(name, value)
    for series in data.get("series") or []:
        if settings.get("trendline") is not None:
            series["trend"] = TRENDLINES[settings["trendline"]]
        if settings.get("error_bars") is not None:
            series["err"] = copy.deepcopy(ERROR_BARS[settings["error_bars"]])
    for name, key in (("rotation_x", "rotX"), ("rotation_y", "rotY")):
        if settings.get(name) is not None:
            data["view3D"] = {**data["view3D"], key: float(settings[name])}


def _style_title(data: dict[str, Any], params: ChartFormatParams, object_id: int) -> None:
    """Give the chart's title the outline and the effects of ``params``."""
    line, width = params.title_line, params.title_line_width
    effect, reflection = params.title_effect, params.title_reflection
    if line is None and width is None and effect is None and reflection is None:
        return
    if not data.get("title"):
        raise _needs("此图表没有标题。请先添加图表标题。", object_id)
    if line is not None and line != "none" and not _COLOR.fullmatch(line):
        raise _bad("title_line", line, "a colour such as '#FFFFFF', or 'none'")
    if width is not None and not 0 < width <= MAX_LINE_WIDTH:
        raise _bad("title_line_width", width, "more than 0 points")
    if effect is not None and effect not in (*EFFECTS, NO_SHADOW):
        raise _bad("title_effect", effect, f"one of {', '.join((*EFFECTS, NO_SHADOW))}")
    props = dict(data.get("titleTx") or {})
    effects = styled_letters(title_effects(props), line, width, effect, reflection)
    props.pop("shadow", None)
    props.pop("effects", None)
    if effects:
        props["effects"] = effects
    data["titleTx"] = props


def format_chart(session: DocumentSession, params: ChartFormatParams) -> dict[str, Any]:
    """Body of ``ledger.chart.format``."""
    sheet = sheet_of(session, params.sheet)
    check_sheet(sheet, "objects")
    obj = _drawing(sheet, params.object_id)
    if obj.kind != "chart":
        raise _bad("object_id", params.object_id, "the id of a chart")
    if params.layout is not None and params.layout not in LAYOUTS:
        raise _bad("layout", params.layout, f"1 to {len(LAYOUTS)}")
    if params.legend is not None and params.legend not in LEGENDS:
        raise _bad("legend", params.legend, f"one of {', '.join(LEGENDS)}")
    data = copy.deepcopy(obj.chart_data or {})
    if params.rotation_x is not None and not -90 <= params.rotation_x <= 90:
        raise _bad("rotation_x", params.rotation_x, "-90 to 90")
    if params.rotation_y is not None and not 0 <= params.rotation_y <= 360:
        raise _bad("rotation_y", params.rotation_y, "0 to 360")
    turned = params.rotation_x is not None or params.rotation_y is not None
    if turned and not data.get("view3D"):
        raise _bad("rotation_x", params.rotation_x, "left out: the chart is not 3-D")
    if (params.wall_fill or params.floor_fill) and not data.get("view3D"):
        raise _needs("只有三维图表才有背景墙和基底。", obj.id)
    for field, table in (("trendline", TRENDLINES), ("error_bars", ERROR_BARS)):
        value = getattr(params, field)
        if value is None:
            continue
        if value not in table:
            raise _bad(field, value, f"one of {', '.join(table)}")
        if value != "none" and not can_analyse(ChartData.from_dict(data)):
            raise _needs("此图表类型不支持趋势线和误差线。", obj.id)
    kind = str(data.get("kind") or "")
    if params.drop_lines and kind not in LINE_KINDS | AREA_KINDS:
        raise _needs("只有折线图和面积图才有垂直线。", obj.id)
    if (params.high_low_lines or params.up_down_bars) and kind not in LINE_KINDS:
        raise _needs("只有折线图才有高低点连线和涨/跌柱线。", obj.id)
    _style_title(data, params, obj.id)
    if params.reset:
        _reset(data)
    if params.layout is not None:
        _apply(data, LAYOUTS[params.layout])
    _apply(data, vars(params))
    _record(session, sheet, obj.id, "设置图表格式", {"chart_data": data})
    return {"sheet": sheet.name, "object_id": obj.id}


def move_chart(session: DocumentSession, params: MoveChartParams) -> dict[str, Any]:
    """Body of ``ledger.chart.move``."""
    from atboffice.modules.spreadsheet.calc.references import quote_sheet

    led = ledger(session)
    sheet = sheet_of(session, params.sheet)
    check_sheet(sheet, "objects")
    obj = _drawing(sheet, params.object_id)
    if obj.kind != "chart":
        raise _bad("object_id", params.object_id, "the id of a chart")
    name = params.to_sheet.strip()
    target = next((s for s in led.workbook.sheets if s.name.lower() == name.lower()), None)
    if target is sheet:
        return {"sheet": sheet.name, "object_id": obj.id}
    if target is not None:
        check_sheet(target, "objects")
    else:
        check_workbook_structure(led.workbook)
        try:
            led.workbook.validate_new_name(name)
        except ValueError as exc:
            raise CommandError(
                ERROR_INVALID_PARAMS, str(exc), detail={"to_sheet": params.to_sheet}
            ) from exc
    with led.structure_edit("move_chart", label=safe_tr("移动图表")) as workbook:
        if target is None:
            target = workbook.add_sheet(name)
        moved = obj.clone()
        moved.id = max((o.id for o in target.drawings), default=0) + 1
        moved.z_index = max((o.z_index for o in target.drawings), default=-1) + 1
        source = (moved.chart_data or {}).get("source")
        if isinstance(source, dict):
            text = str(source.get("data_range") or "")
            if text and "!" not in text:  # it named cells of the sheet it was on
                equals = "=" if text.startswith("=") else ""
                source["data_range"] = f"{equals}{quote_sheet(sheet.name)}!{text.lstrip('=')}"
        sheet.drawings[:] = [o for o in sheet.drawings if o.id != obj.id]
        target.drawings.append(moved)
        sheet.dirty = target.dirty = True
    return {"sheet": target.name, "object_id": moved.id}


def commands() -> list[CommandSpec]:
    """The chart commands."""
    return [
        CommandSpec(
            name="ledger.chart.format",
            label="设置图表格式",
            run=format_chart,
            params_model=ChartFormatParams,
            kind=SPREADSHEET,
            summary="设置图表的布局、坐标轴、图例、数据标签、趋势线、误差线、折线、涨/跌柱线、填充和三维旋转",
        ),
        CommandSpec(
            name="ledger.chart.move",
            label="移动图表",
            run=move_chart,
            params_model=MoveChartParams,
            kind=SPREADSHEET,
            summary="把图表移到另一张工作表，工作表不存在时新建",
        ),
    ]
