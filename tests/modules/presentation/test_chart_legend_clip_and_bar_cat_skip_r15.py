# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Side legends stay in the chart, and crowded bar chart categories are thinned (#1193)."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.presentation.chart.io import chart_to_xml, parse_chart_xml
from atboffice.modules.presentation.chart.model import ChartData, SeriesData
from atboffice.modules.presentation.chart.painter import ChartPainter
from atboffice.modules.presentation.chart.renderers import common

BOUNDS = QRectF(40, 40, 400, 260)


class TextLog(QPainter):
    """A painter that notes the texts drawn and where."""

    def __init__(self, image: QImage) -> None:
        super().__init__(image)
        self.texts: list[tuple[str, QRectF]] = []

    def drawText(self, *args) -> None:  # noqa: N802 - Qt's name
        if isinstance(args[0], QRectF):
            self.texts.append((args[2], QRectF(args[0])))
        super().drawText(*args)


def _paint(chart: ChartData, clip: QRectF | None = None) -> tuple[QImage, list]:
    image = QImage(480, 700, QImage.Format.Format_RGB32)
    image.fill(QColor("#FF00FF"))
    painter = TextLog(image)
    if clip is not None:
        painter.setClipRect(clip)
    ChartPainter.paint_chart(painter, chart, BOUNDS)
    painter.end()
    return image, painter.texts


def _chart(kind: str, n_series: int, n_cats: int, **more) -> ChartData:
    series = [SeriesData(name=f"S{i}", vals=[float(i + 1)] * n_cats) for i in range(n_series)]
    cats = [f"c{i}" for i in range(n_cats)]
    return ChartData(kind=kind, cats=cats, series=series, **more)


def _outside_is_untouched(image: QImage, frame: QRectF) -> bool:
    frame = frame.adjusted(-2, -2, 2, 2)
    return all(
        frame.contains(x, y) or QColor(image.pixel(x, y)).name() == "#ff00ff"
        for x in range(0, image.width(), 2)
        for y in range(0, image.height(), 2)
    )


@pytest.mark.parametrize("side", ["r", "l", "tr"])
def test_a_long_side_legend_stays_in_the_chart(qapp, side: str) -> None:
    image, texts = _paint(_chart("line", 207, 5, legend=side))
    assert _outside_is_untouched(image, BOUNDS)
    entries = [(t, rect) for t, rect in texts if t.startswith("S")]
    # The first ones are shown whole; none is cut at the lower edge.
    assert [t for t, _r in entries] == [f"S{i}" for i in range(len(entries))]
    assert 5 < len(entries) < 30
    assert entries[-1][1].bottom() <= BOUNDS.bottom()


def test_a_legend_that_fits_shows_every_entry(qapp) -> None:
    _image, texts = _paint(_chart("line", 6, 5, legend="r"))
    assert [t for t, _r in texts if t.startswith("S")] == [f"S{i}" for i in range(6)]


def test_the_legend_keeps_to_a_clip_already_set(qapp) -> None:
    clip = QRectF(40, 40, 400, 60)  # a chart partly under frozen rows
    image, _texts = _paint(_chart("line", 207, 5, legend="r"), clip)
    assert _outside_is_untouched(image, clip)


def test_the_legend_leaves_no_clip_behind(qapp) -> None:
    image = QImage(400, 300, QImage.Format.Format_RGB32)
    painter = QPainter(image)
    items = [("A", QColor("red"))]
    common.draw_legend(painter, items, "r", QRectF(0, 0, 400, 300))
    assert not painter.hasClipping()
    painter.end()


def _categories(chart: ChartData) -> list[tuple[str, QRectF]]:
    _image, texts = _paint(chart)
    return [(t, rect) for t, rect in texts if t.startswith("c")]


@pytest.mark.parametrize("rev", [False, True])
def test_crowded_bar_categories_are_thinned(qapp, rev: bool) -> None:
    chart = _chart("bar", 1, 71, legend="none", ax={"c": {"rev": rev}})
    shown = _categories(chart)
    numbers = [int(t[1:]) for t, _r in shown]
    step = numbers[1]
    assert step > 1
    assert numbers == list(range(0, 71, step))
    centres = sorted(rect.center().y() for _t, rect in shown)
    height = shown[0][1].height()
    assert all(b - a >= height for a, b in zip(centres, centres[1:], strict=False))


def test_bar_categories_with_room_are_all_shown(qapp) -> None:
    for n in (8, 12):
        assert len(_categories(_chart("bar", 1, n, legend="none"))) == n


def test_the_interval_of_the_file_is_used_and_kept(qapp) -> None:
    chart = _chart("bar", 1, 12, legend="none", ax={"c": {"tick_lbl_skip": 3}})
    assert [t for t, _r in _categories(chart)] == ["c0", "c3", "c6", "c9"]
    xml = chart_to_xml(chart)
    assert "<c:tickLblSkip val=" in (xml if isinstance(xml, str) else xml.decode())
    again = parse_chart_xml(xml)
    assert again is not None and again.ax["c"]["tick_lbl_skip"] == 3
