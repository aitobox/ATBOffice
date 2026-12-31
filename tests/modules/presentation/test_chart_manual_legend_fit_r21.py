# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1338: a legend given its box by hand sets its lines closer before it leaves some out."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QFont, QFontInfo, QFontMetricsF, QImage, QPainter

from atboffice.modules.presentation.chart.renderers import common
from tests.modules.presentation.bar_chart_r21_helpers import OUTDOOR, outdoor_bars, paint


@pytest.mark.parametrize("size", [(700, 480), (900, 620)])
def test_the_gallery_legend_shows_every_series(qapp, monkeypatch, size) -> None:
    places = paint(monkeypatch, outdoor_bars(), *size).places(OUTDOOR)
    assert [name for name, _rect in places] == OUTDOOR[::-1]
    middles = [rect.center().y() for _name, rect in places]
    steps = [b - a for a, b in zip(middles, middles[1:], strict=False)]
    assert steps == pytest.approx([steps[0]] * 9)


def _font() -> QFont:
    font = common.chart_font()
    font.setPointSizeF(11.0)
    return font


def _shown(line: float, *, across: bool = False, n: int = 10) -> int:
    """How many of ``n`` entries a narrow box with room for lines of ``line`` px shows."""

    class Log(QPainter):
        count = 0

        def drawText(self, *args) -> None:  # noqa: N802 - Qt's name
            Log.count += 1

    image = QImage(300, 600, QImage.Format.Format_RGB32)
    painter = Log(image)
    painter.setFont(_font())
    items = [(f"Name {i}", QColor("red")) for i in range(n)]
    height = QFontMetricsF(painter.font()).height()
    box = QRectF(0, 0, 40, line * n)
    common._draw_placed_items(painter, items, box, None, 8.0, 8.0, height, across=across)
    painter.end()
    return Log.count


def test_lines_get_closer_only_down_to_the_size_of_the_font(qapp) -> None:
    font = _font()
    height, size = QFontMetricsF(font).height(), QFontInfo(font).pixelSize()
    assert height > size * 1.1
    assert _shown(height) == 10
    assert _shown(size * 1.06) == 10
    assert _shown(size * 0.9) < 10  # as before: whole lines, the rest left out
    assert _shown(size * 1.06, across=True) < 10
