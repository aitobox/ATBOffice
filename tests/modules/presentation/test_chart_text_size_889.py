# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Chart text sizes: set for the whole chart, or Office's defaults (#889)."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.presentation.chart.io import chart_to_xml, parse_chart_xml
from atboffice.modules.presentation.chart.model import ChartData
from atboffice.modules.presentation.chart.painter import ChartPainter, _axis_font
from atboffice.modules.presentation.io.pptx_reader import read_pptx

DOCS = Path(__file__).parents[2] / "docs/powerpoint"
SCATTER = DOCS / "craft/poi__e52b242513cc__scatter-chart.pptx"
CHART_2D = DOCS / "craft/openxml-sdk__8f4c4f134413__Chart_2D.pptx"


def _chart(deck: Path) -> ChartData:
    raw = next(s.chart for s in read_pptx(deck).slides[0].shapes if s.is_chart)
    return raw if isinstance(raw, ChartData) else ChartData.from_dict(raw)


def test_chart_text_takes_the_size_set_for_the_whole_chart(qapp) -> None:
    for deck in (SCATTER, CHART_2D):
        chart = _chart(deck)
        assert (chart.fsz, chart.fsz_own) == (18.0, True)
        assert _axis_font(chart, "c").pointSizeF() == 18.0
        assert chart.title_size() == pytest.approx(21.6)
    again = parse_chart_xml(chart_to_xml(_chart(SCATTER)))
    assert (again.fsz, again.title_size()) == (18.0, pytest.approx(21.6))


def test_chart_text_defaults_to_office_sizes(qapp) -> None:
    chart = ChartData.create_sample()
    assert chart.title_size() == 18.0
    assert _axis_font(chart, "v").pointSizeF() == 10.0
    chart.title_tx = {"sz": 12.0, "b": False}
    chart.title = "Own"
    assert chart.title_size() == 12.0
    assert 'sz="1200" b="0"' in chart_to_xml(chart)
    assert ChartData.from_dict({**chart.to_dict(), "fsz": "x"}).fsz == 10.0


def test_chart_text_on_a_slide_is_measured_in_points(qapp) -> None:
    def title_rows(paint) -> int:
        chart = ChartData.create_sample()
        chart.title, chart.title_tx = "HHHH", {"sz": 30.0}
        img = QImage(400, 300, QImage.Format.Format_RGB32)
        img.fill(QColor("white"))
        painter = QPainter(img)
        paint(painter, chart, QRectF(0, 0, 400, 300))
        painter.end()
        rows = [
            y
            for y in range(70)
            if any(img.pixelColor(x, y).lightness() < 110 for x in range(150, 250))
        ]
        return rows[-1] - rows[0] + 1 if rows else 0

    pixels, points = (
        title_rows(ChartPainter.paint_chart),
        title_rows(ChartPainter.paint_chart_in_points),
    )
    assert points == pytest.approx(pixels * 0.75, abs=2)
