# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Paints bar charts for the round 21 tests and notes where bars and texts are."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QRectF
from PySide6.QtGui import QImage, QPainter

from atboffice.modules.presentation.chart.model import ChartData, SeriesData
from atboffice.modules.presentation.chart.painter import ChartPainter
from atboffice.modules.presentation.chart.renderers import bar_column
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx

GALLERY = Path(__file__).parents[2] / "docs/excel/craft/openxml-sdk__afeb8775a628__xl8galry.xlsx"
#: The series of the chart sheet "Outdoor Bars", in the order of the file.
OUTDOOR = ["North", "South", "East", "West", "Northeast"]
OUTDOOR += ["Central", "Mountain", "Pacific", "Foo", "Bar"]


@dataclass
class Painted:
    """Bars in the order they were painted, and texts with their rectangles."""

    bars: list[tuple[str, QRectF]] = field(default_factory=list)
    texts: list[tuple[str, QRectF]] = field(default_factory=list)

    def places(self, names: list[str]) -> list[tuple[str, QRectF]]:
        return [(text, rect) for text, rect in self.texts if text in names]


class _Log(QPainter):
    def __init__(self, image: QImage, out: Painted) -> None:
        super().__init__(image)
        self._out = out

    def drawText(self, *args) -> None:  # noqa: N802 - Qt's name
        if isinstance(args[0], QRectF):
            self._out.texts.append((args[2], QRectF(args[0])))
        super().drawText(*args)


def paint(monkeypatch, chart: ChartData, width: int = 700, height: int = 480) -> Painted:
    out = Painted()
    real = bar_column._paint_bar

    def spy(painter, rect, col, *args, **kwargs):
        out.bars.append((col.name(), QRectF(rect)))
        return real(painter, rect, col, *args, **kwargs)

    monkeypatch.setattr(bar_column, "_paint_bar", spy)
    image = QImage(width, height, QImage.Format.Format_RGB32)
    painter = _Log(image, out)
    ChartPainter.paint_chart(painter, chart, QRectF(0, 0, width, height))
    painter.end()
    return out


def outdoor_bars() -> ChartData:
    book = read_xlsx(GALLERY)
    (sheet,) = [s for s in book.sheets if s.name == "Outdoor Bars"]
    (obj,) = [o for o in sheet.drawings if getattr(o, "chart_data", None)]
    chart = obj.chart_data
    return chart if isinstance(chart, ChartData) else ChartData.from_dict(chart)


def bar_chart(kind: str = "bar", n: int = 3, **more) -> ChartData:
    colors = ["#ff0000", "#00ff00", "#0000ff"]
    series = [SeriesData(name=f"S{i}", vals=[float(i + 1), 2.0], color=colors[i]) for i in range(n)]
    more.setdefault("legend", "r")
    return ChartData(kind=kind, cats=["a", "b"], series=series, **more)
