# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``ledger.chart.save_template`` and ``ledger.chart.apply_template``: .crtx files (#905).

A chart template is a small package with one chart part, the format Office's own "Save as
Template" writes. Applying one takes its type, layout and colours; the chart keeps its
data, its titles and the cells it is drawn from.
"""

from __future__ import annotations

import copy
import io
import os
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from atboffice.control.commands import ERROR_INVALID_PARAMS, CommandError, CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.core.i18n import safe_tr
from atboffice.modules.presentation.chart.io import chart_to_xml, parse_chart_xml
from atboffice.modules.presentation.chart.model import CH_PALETTE, ChartData
from atboffice.modules.spreadsheet.commands._common import ledger, sheet_of
from atboffice.modules.spreadsheet.commands.charts import _bad
from atboffice.modules.spreadsheet.commands.drawings import _drawing, _record
from atboffice.modules.spreadsheet.commands.protection import check_sheet
from atboffice.modules.spreadsheet.commands.session import SPREADSHEET

SUFFIX = ".crtx"
_CHART_PART = "chart/charts/chart1.xml"
_MAX_BYTES = 8 * 1024 * 1024
_REL_DOC = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"
_CT_CHART = "application/vnd.openxmlformats-officedocument.drawingml.chart+xml"
_HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'

#: What a template sets: chart settings that say how it looks, not what it shows.
_LOOK = (
    "kind",
    "legend",
    "gridY",
    "gridX",
    "labels",
    "lblKind",
    "fsz",
    "fszOwn",
    "bg",
    "plotBg",
    "plotBorder",
    "border",
    "view3D",
    "wall",
    "floor",
    "barShape",
    "dropLines",
    "hiLowLines",
    "upDownBars",
    "dataTable",
    "dataTableKeys",
)
_SERIES_LOOK = ("color", "line", "marker", "smooth", "fill", "plot", "secondary")
_AXIS_OWN = ("title", "titleTx", "min", "max")


@dataclass
class SaveChartTemplateParams:
    """Save a chart's type, layout and colours as a chart template.

    Attributes:
        object_id: The chart's id on its sheet.
        path: The ``.crtx`` file to write.
        overwrite: Replace the file when there is one.
        sheet: Sheet name; the active sheet when omitted.
    """

    object_id: int
    path: str
    overwrite: bool = False
    sheet: str | None = None


@dataclass
class ApplyChartTemplateParams:
    """Give a chart the type, layout and colours of a chart template.

    Attributes:
        object_id: The chart's id on its sheet.
        path: The ``.crtx`` file to read.
        sheet: Sheet name; the active sheet when omitted.
    """

    object_id: int
    path: str
    sheet: str | None = None


def _chart(session: DocumentSession, object_id: int, sheet_name: str | None) -> tuple[Any, Any]:
    sheet = sheet_of(session, sheet_name)
    obj = _drawing(sheet, object_id)
    if obj.kind != "chart":
        raise _bad("object_id", object_id, "the id of a chart")
    return sheet, obj


def template_bytes(chart_data: dict[str, Any]) -> bytes:
    """The ``.crtx`` package for a chart, without the cells it is drawn from."""
    data = {k: v for k, v in chart_data.items() if k not in ("source", "embedded_workbook")}
    parts = {
        "[Content_Types].xml": f"{_HEAD}<Types "
        'xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" '
        'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        f'<Override PartName="/{_CHART_PART}" ContentType="{_CT_CHART}"/></Types>',
        "_rels/.rels": f"{_HEAD}<Relationships "
        'xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f'<Relationship Id="rId1" Type="{_REL_DOC}" Target="{_CHART_PART}"/></Relationships>',
        _CHART_PART: chart_to_xml(ChartData.from_dict(data)),
    }
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as package:
        for name, text in parts.items():
            package.writestr(name, text)
    return out.getvalue()


def read_template(path: Path, theme_accents: list[str] | None = None) -> dict[str, Any]:
    """The chart in a ``.crtx`` file, as chart data. Raises ``ValueError`` for other files."""
    try:
        with zipfile.ZipFile(path) as package:
            name = next(
                (
                    n
                    for n in package.namelist()
                    if n.lower().endswith(".xml") and "/charts/chart" in f"/{n.lower()}"
                ),
                None,
            )
            if name is None or package.getinfo(name).file_size > _MAX_BYTES:
                raise ValueError(f"{path.name} holds no chart")
            xml = package.read(name)
        return parse_chart_xml(xml, theme_accents=theme_accents).to_dict()
    except (zipfile.BadZipFile, SyntaxError, KeyError) as exc:
        raise ValueError(str(exc)) from exc


def _write(path: Path, data: bytes) -> None:
    """Write ``data`` beside ``path`` and move it there, so a failure leaves the old file."""
    handle, temp = tempfile.mkstemp(dir=path.parent, prefix=".atb-", suffix=SUFFIX)
    try:
        with os.fdopen(handle, "wb") as fh:
            fh.write(data)
        os.replace(temp, path)
    except OSError:
        Path(temp).unlink(missing_ok=True)
        raise


def save_template(session: DocumentSession, params: SaveChartTemplateParams) -> dict[str, Any]:
    """Body of ``ledger.chart.save_template``."""
    _sheet, obj = _chart(session, params.object_id, params.sheet)
    path = Path(params.path).expanduser()
    if path.suffix.lower() != SUFFIX:
        path = path.with_name(path.name + SUFFIX)
    if path.exists() and not params.overwrite:
        raise CommandError(
            ERROR_INVALID_PARAMS, safe_tr("文件已存在。"), detail={"path": str(path)}
        )
    try:
        _write(path, template_bytes(obj.chart_data or {}))
    except OSError as exc:
        raise CommandError(
            ERROR_INVALID_PARAMS, str(exc), detail={"path": str(path), "reason": "write"}
        ) from exc
    return {"path": str(path)}


def with_look(data: dict[str, Any], look: dict[str, Any]) -> dict[str, Any]:
    """Chart data ``data`` with the type, layout and colours of ``look``."""
    out = copy.deepcopy(data)
    for key in _LOOK:
        if key in look:
            out[key] = copy.deepcopy(look[key])
        else:
            out.pop(key, None)
    axes = copy.deepcopy(look.get("ax") or {})
    if "s" in axes:  # the depth axis; a chart may have none of its own
        axes["s"] = {k: v for k, v in (axes["s"] or {}).items() if k not in _AXIS_OWN}
    for key, old in (out.get("ax") or {}).items():
        if (key in ("c", "v") or (key == "s" and key in axes)) and isinstance(old, dict):
            entry = {k: v for k, v in axes.get(key, {}).items() if k not in _AXIS_OWN}
            axes[key] = entry | {k: old[k] for k in _AXIS_OWN if k in old}
    out["ax"] = axes
    styles = look.get("series") or []
    for i, series in enumerate(out.get("series") or []):
        for key in _SERIES_LOOK:
            series.pop(key, None)
        if i < len(styles):
            series |= {k: copy.deepcopy(styles[i][k]) for k in _SERIES_LOOK if k in styles[i]}
        else:
            series["color"] = CH_PALETTE[i % len(CH_PALETTE)]
    return out


def apply_template(session: DocumentSession, params: ApplyChartTemplateParams) -> dict[str, Any]:
    """Body of ``ledger.chart.apply_template``."""
    sheet, obj = _chart(session, params.object_id, params.sheet)
    check_sheet(sheet, "objects")
    path = Path(params.path).expanduser()
    accents = list(getattr(ledger(session).workbook, "theme_colors", None) or [])[4:10]
    try:
        look = read_template(path, accents or None)
    except (OSError, ValueError) as exc:
        raise CommandError(
            ERROR_INVALID_PARAMS,
            safe_tr("无法读取图表模板。"),
            detail={"path": str(path), "error": str(exc)},
        ) from exc
    data = with_look(obj.chart_data or {}, look)
    _record(session, sheet, obj.id, "应用图表模板", {"chart_data": data})
    return {"sheet": sheet.name, "object_id": obj.id, "kind": data.get("kind")}


def commands() -> list[CommandSpec]:
    """The chart template commands."""
    return [
        CommandSpec(
            name="ledger.chart.save_template",
            label="另存为模板",
            run=save_template,
            params_model=SaveChartTemplateParams,
            kind=SPREADSHEET,
            summary="把图表的类型、布局和颜色保存为图表模板 (.crtx)",
            read_only=True,  # the workbook itself does not change
        ),
        CommandSpec(
            name="ledger.chart.apply_template",
            label="应用图表模板",
            run=apply_template,
            params_model=ApplyChartTemplateParams,
            kind=SPREADSHEET,
            summary="把图表模板 (.crtx) 的类型、布局和颜色用于图表，数据和标题不变",
        ),
    ]
