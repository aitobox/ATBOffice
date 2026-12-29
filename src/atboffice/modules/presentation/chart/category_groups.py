# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The outer levels of a multi-level category axis, in rows below its labels (#1219)."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPen

from atboffice.modules.presentation.chart.model import ChartData
from atboffice.modules.presentation.chart.upright_labels import draw_upright

#: The most that all labels below the plot take of the height of the chart area.
_SHARE = 0.65
#: The most that one row of upright labels takes of it.
_ROW_SHARE = 0.25
#: Room around the text of a row.
_PAD = 6.0

#: First and last place of a group, and its label.
Group = tuple[int, int, str]


@dataclass(frozen=True)
class GroupRow:
    """One level: its groups, and how high its row is."""

    groups: list[Group]
    height: float
    upright: bool


def _groups(level: list[tuple[int, str]], n_cats: int) -> list[Group]:
    """The groups of a level that start within the axis; each ends where the next one starts."""
    starts = sorted(i for i, _label in level if 0 <= i < n_cats)
    return [
        (start, next((i for i in starts if i > start), n_cats), label)
        for start, label in level
        if 0 <= start < n_cats
    ]


def plan_rows(
    chart: ChartData, fm: QFontMetricsF, plot_width: float, area_height: float, leaf_height: float
) -> list[GroupRow]:
    """The rows that fit below the labels of the axis, innermost level first.

    A level whose labels are mostly wider than their groups reads upwards. The outermost
    levels are left out when the chart is too low, so that the plot keeps its room.
    """
    n_cats = len(chart.cats)
    if not n_cats:
        return []
    slot = plot_width / n_cats
    left = area_height * _SHARE - leaf_height
    rows: list[GroupRow] = []
    for level in chart.cat_groups:
        groups = _groups(level, n_cats)
        widths = [(fm.horizontalAdvance(label), (b - a) * slot) for a, b, label in groups]
        upright = sum(text > room for text, room in widths) * 2 > len(widths)
        height = fm.height() + _PAD
        if upright:
            longest = max(text for text, _room in widths)
            height = max(height, min(longest + _PAD + 2.0, area_height * _ROW_SHARE))
        if height > left:
            break
        left -= height
        rows.append(GroupRow(groups, height, upright))
    return rows


def draw_rows(
    painter: QPainter,
    rows: list[GroupRow],
    plot_rect: QRectF,
    slot: float,
    leaf_height: float,
    fm: QFontMetricsF,
    color: QColor,
) -> None:
    """Each group's label centred under its categories, with dividers between the groups.

    A label that does not fit is shortened, or left out where not even that can be read.
    """
    divider = QColor(color)
    divider.setAlphaF(divider.alphaF() * 0.5)
    top = plot_rect.bottom() + 2.0
    y = plot_rect.bottom() + leaf_height
    bottom = y + sum(row.height for row in rows)
    readable = fm.horizontalAdvance("nn…")
    flags = int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter)
    for row in rows:
        edges = [
            (plot_rect.left() + a * slot, plot_rect.left() + b * slot) for a, b, _ in row.groups
        ]
        painter.setPen(QPen(color))
        if row.upright:
            labels = [label for _a, _b, label in row.groups]
            centers = [(x1 + x2) / 2.0 for x1, x2 in edges]
            draw_upright(painter, labels, centers, y + _PAD / 2.0, row.height - _PAD, fm)
        else:
            for (_a, _b, label), (x1, x2) in zip(row.groups, edges, strict=True):
                if fm.horizontalAdvance(label) > x2 - x1:
                    if x2 - x1 < readable:
                        continue
                    label = fm.elidedText(label, Qt.TextElideMode.ElideRight, x2 - x1)
                painter.drawText(QRectF(x1, y, x2 - x1, row.height), flags, label)
        painter.setPen(QPen(divider, 0.75))
        for k, (x1, x2) in enumerate(edges):
            if k == 0:
                painter.drawLine(QPointF(x1, top), QPointF(x1, bottom))
            painter.drawLine(QPointF(x2, top), QPointF(x2, bottom))
        y += row.height
