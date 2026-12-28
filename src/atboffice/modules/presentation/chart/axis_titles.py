# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Titles of the category, value and depth axes (``c:catAx/c:title`` and so on) (#879).

``ChartData.ax["c"]``, ``ax["v"]`` and ``ax["s"]`` hold them as ``"title"`` (the text) and
``"titleTx"`` (size, bold, colour, ``"flat"`` for a title at the side written horizontally and
``"vert"`` for one of upright letters below each other).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QFont, QFontMetricsF, QPainter, QPen

from atboffice.modules.presentation.chart.axis_xml import STACKED
from atboffice.modules.presentation.chart.renderers.common import chart_font, resolve_color
from atboffice.modules.presentation.chart.renderers.three_d import is_3d_bar

_GAP = 4.0
#: From one stacked letter to the next, and from column to column, in heights of the font
#: size, as Excel 2010 draws them (#1129).
_STACK_STEP = 1.5

#: Chart kinds whose value axis runs along the bottom.
_HORIZONTAL = frozenset({"bar", "barStacked", "barPct"})
_NO_AXES = frozenset({"pie", "doughnut", "radar", "radarFilled", "radarMarkers", "surface"})


@dataclass
class _Title:
    lines: list[str]  # rows of text, or columns of letters when stacked
    font: QFont
    color: Any
    width: float
    height: float
    turned: bool = False
    step: float = 0.0  # between stacked letters; 0 for text in rows

    def draw(self, painter: QPainter, box: QRectF) -> None:
        """Draw the title in the middle of ``box``."""
        center = int(Qt.AlignmentFlag.AlignCenter)
        painter.setFont(self.font)
        if self.step:
            left = box.center().x() - self.width / 2.0
            for i, column in enumerate(self.lines):
                top = box.center().y() - len(column) * self.step / 2.0
                for j, letter in enumerate(column):
                    cell = QRectF(left + i * self.step, top + j * self.step, self.step, self.step)
                    painter.drawText(cell, center | int(Qt.TextFlag.TextDontClip), letter)
        elif self.turned:
            painter.translate(box.center())
            painter.rotate(-90.0)
            across = QRectF(-self.height / 2.0, -self.width / 2.0, self.height, self.width)
            painter.drawText(across, center, "\n".join(self.lines))
        else:
            painter.drawText(box, center, "\n".join(self.lines))


def _stacked_columns(text: str, room: int) -> list[str]:
    """``text`` in columns of up to ``room`` letters, broken between words where possible."""
    columns: list[str] = []
    for line in text.split("\n"):
        column = ""
        for word in line.split():
            if column and len(column) + 1 + len(word) > room:
                columns.append(column)
                column = ""
            column = f"{column} {word}" if column else word
            while len(column) > room:
                columns.append(column[:room])
                column = column[room:]
        columns.append(column)
    return columns


def _layout(axis: dict[str, Any], base_size: float, *, side: bool, room: float) -> _Title:
    """Measure the title of ``axis``; ``room`` is the height stacked letters may take."""
    text = str(axis.get("title") or "")
    props = axis.get("titleTx") or {}
    font = chart_font()
    font.setPointSizeF(max(1.0, float(props.get("sz") or base_size)))
    font.setBold(bool(props.get("b", True)))
    metrics = QFontMetricsF(font)
    color = props.get("color")
    if side and props.get("vert") in STACKED:
        step = max(1.0, metrics.fontDpi() * font.pointSizeF() / 72.0) * _STACK_STEP
        columns = _stacked_columns(text, max(1, int(room / step)))
        if props["vert"] == "wordArtVertRtl":
            columns.reverse()
        height = max(len(column) for column in columns) * step
        return _Title(columns, font, color, len(columns) * step, height, step=step)
    lines = text.split("\n")
    long = max(metrics.horizontalAdvance(line) for line in lines) + 2.0
    thick = metrics.lineSpacing() * len(lines)
    if side and not props.get("flat"):
        return _Title(lines, font, color, thick, long, turned=True)
    return _Title(lines, font, color, long, thick)


def draw_axis_titles(painter: QPainter, chart: Any, area: QRectF, default_color: str) -> QRectF:
    """Draw the axis titles along the edges of ``area``; returns what is left for the plot.

    The title of the depth axis of a 3-D chart stands at the right, next to the floor.
    """
    if chart.kind in _NO_AXES:
        return area
    rest = QRectF(area)
    side, below = ("c", "v") if chart.kind in _HORIZONTAL else ("v", "c")
    on_top = below == "v" and (chart.ax.get("v") or {}).get("pos") == "t" and not is_3d_bar(chart)
    titles: dict[str, _Title] = {}
    for key in (below, side, "s"):
        axis = chart.ax.get(key) or {}
        if not str(axis.get("title") or "") or axis.get("delete"):
            continue
        base_size = float(chart.fsz or 10.0)
        title = _layout(axis, base_size, side=key != below, room=rest.height())
        left = QRectF(rest)
        if key == below and on_top:
            left.setTop(rest.top() + title.height + _GAP)
        elif key == below:
            left.setBottom(rest.bottom() - title.height - _GAP)
        elif key == side:
            left.setLeft(rest.left() + title.width + _GAP)
        else:
            left.setRight(rest.right() - title.width - _GAP)
        if key == "s" and (left.width() < area.width() / 3.0 or left.height() < 20.0):
            continue  # the plot matters more than this title
        titles[key] = title
        rest = left
    if rest.width() < 20.0 or rest.height() < 20.0:
        return area  # no room: the plot matters more than its titles
    for key, title in titles.items():
        painter.save()
        painter.setPen(QPen(resolve_color(title.color or default_color, default_color)))
        if key == below:
            y = area.top() if on_top else area.bottom() - title.height
            box = QRectF(rest.left(), y, rest.width(), title.height)
        else:
            top = rest.center().y() - title.height / 2.0
            x = area.left()
            if key == "s":
                x = area.right() - title.width
                # Beside the floor, which is the lower part of the plot.
                top = min(rest.bottom() - rest.height() * 0.2, rest.bottom() - title.height / 2.0)
                top = max(rest.top(), top - title.height / 2.0)
            box = QRectF(x, top, title.width, title.height)
        title.draw(painter, box)
        painter.restore()
    return rest
