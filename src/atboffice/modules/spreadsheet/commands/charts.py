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
from atboffice.modules.spreadsheet.commands._common import sheet_of
from atboffice.modules.spreadsheet.commands.drawings import _drawing, _record
from atboffice.modules.spreadsheet.commands.protection import check_sheet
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
    reset: bool = False
    sheet: str | None = None


def _bad(field: str, value: Any, expected: str) -> CommandError:
    return CommandError(
        ERROR_INVALID_PARAMS, f"{field} must be {expected}, not {value!r}", detail={field: value}
    )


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
    if settings.get("legend") is not None:
        data["legend"] = settings["legend"]
    for name, key in (("plot_fill", "plotBg"), ("chart_fill", "bg")):
        if settings.get(name) is not None:
            data[key] = _fill(name, settings[name])
    for name, key in (("rotation_x", "rotX"), ("rotation_y", "rotY")):
        if settings.get(name) is not None:
            data["view3D"] = {**data["view3D"], key: float(settings[name])}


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
    if params.reset:
        _reset(data)
    if params.layout is not None:
        _apply(data, LAYOUTS[params.layout])
    _apply(data, vars(params))
    _record(session, sheet, obj.id, "设置图表格式", {"chart_data": data})
    return {"sheet": sheet.name, "object_id": obj.id}


def commands() -> list[CommandSpec]:
    """The chart commands."""
    return [
        CommandSpec(
            name="ledger.chart.format",
            label="设置图表格式",
            run=format_chart,
            params_model=ChartFormatParams,
            kind=SPREADSHEET,
            summary="设置图表的布局、坐标轴、图例、数据标签、填充和三维旋转",
        ),
    ]
