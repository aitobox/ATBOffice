# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Category labels wider than their slot wrap under the plot (#1380)."""

from __future__ import annotations

from typing import Any

import pytest
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QFontMetricsF, QImage, QPainter

from atboffice.modules.presentation.chart.model import ChartData, SeriesData
from atboffice.modules.presentation.chart.painter import ChartPainter, _axis_font
from atboffice.modules.presentation.chart.wrapped_labels import wrapped_height

LONG = "Test the axis label aligment!"
WRAP = int(Qt.TextFlag.TextWordWrap)


class _Log(QPainter):
    """Notes the flags and the rectangle of each text."""

    def __init__(self, image: QImage) -> None:
        super().__init__(image)
        self.texts: dict[str, tuple[QRectF, int]] = {}

    def drawText(self, *args: Any) -> None:  # noqa: N802 - Qt's name
        if isinstance(args[0], QRectF):
            self.texts[args[2]] = (QRectF(args[0]), int(args[1]))
        super().drawText(*args)


def _chart(cats: list[str], kind: str = "col", **more: Any) -> ChartData:
    series = [SeriesData(name="S", vals=[float(i % 4 + 1) for i in range(len(cats))])]
    return ChartData(kind=kind, cats=cats, series=series, legend="", **more)


def _texts(chart: ChartData, width: int = 420, height: int = 260) -> dict[str, tuple[QRectF, int]]:
    image = QImage(width, height, QImage.Format.Format_RGB32)
    painter = _Log(image)
    ChartPainter.paint_chart(painter, chart, QRectF(0, 0, width, height))
    painter.end()
    return painter.texts


def _metrics(chart: ChartData) -> QFontMetricsF:
    return QFontMetricsF(_axis_font(chart, "c"))


@pytest.mark.parametrize("kind", ["col", "colStacked", "line", "area", "combo"])
def test_a_long_label_has_room_for_all_of_its_lines(qapp: Any, kind: str) -> None:
    chart = _chart([LONG, "Category 2", "Category 3", "Category 4"], kind)
    fm, texts = _metrics(chart), _texts(chart)
    rect, flags = texts[LONG]
    assert fm.horizontalAdvance(LONG) > rect.width()
    assert flags & WRAP
    needed = fm.boundingRect(rect, flags, LONG)
    assert needed.width() <= rect.width()
    assert rect.height() == pytest.approx(2 * fm.lineSpacing(), abs=0.5)
    assert needed.height() <= rect.height() + 0.01
    assert rect.bottom() <= 260.0
    # The short ones stand next to its first line.
    assert texts["Category 2"][0].top() == rect.top()


def test_the_plot_gives_the_room(qapp: Any) -> None:
    short = ["Category 1", "Category 2", "Category 3", "Category 4"]
    plain, wrapped = _chart(short), _chart([LONG, *short[1:]])
    gained = _texts(plain)["Category 2"][0].top() - _texts(wrapped)["Category 2"][0].top()
    fm = _metrics(plain)
    assert gained == pytest.approx(2 * fm.lineSpacing() - fm.height(), abs=0.5)


def test_labels_that_fit_are_drawn_as_before(qapp: Any) -> None:
    _, flags = _texts(_chart(["Category 1", "Category 2", "Category 3"]))["Category 1"]
    assert not flags & WRAP


def test_labels_wrap_under_a_plot_with_depth(qapp: Any) -> None:
    cats = ["Red Pen", "Blue Pen", "Black Pen", "Pencil", "Crayon", "Colored Pencil"]
    chart = _chart(cats, view3d={"rotX": 15, "rotY": 20, "rAngAx": True})
    rect, flags = _texts(chart, 360, 300)["Colored Pencil"]
    fm = _metrics(chart)
    assert flags & WRAP
    assert fm.boundingRect(rect, flags, "Colored Pencil").height() <= rect.height() + 0.01


def test_many_labels_are_still_thinned(qapp: Any) -> None:
    texts = _texts(_chart([f"N {i}" for i in range(20)]), 300)
    shown = [v for k, v in texts.items() if k.startswith("N ")]
    assert 0 < len(shown) < 20
    assert not any(flags & WRAP for _, flags in shown)


def test_a_hidden_axis_takes_no_more_room(qapp: Any) -> None:
    chart = _chart([LONG, "Category 2", "Category 3", "Category 4"], ax={"c": {"delete": True}})
    assert not any(flags & WRAP for _, flags in _texts(chart).values())


def test_the_lines_are_whole_and_leave_the_plot_most_of_the_height(qapp: Any) -> None:
    fm = _metrics(_chart(["a"]))
    line, text = fm.lineSpacing(), "word " * 40
    width = fm.horizontalAdvance("word word ")
    assert wrapped_height([text], width, fm, line * 20.5) == pytest.approx(6 * line)
    assert wrapped_height([text], width, fm, line * 4) == 0.0
    assert wrapped_height(["word"], width, fm, line * 20) == 0.0
    assert wrapped_height([], width, fm, line * 20) == 0.0
    # There is no place to wrap this one at.
    assert wrapped_height(["w" * 40], width, fm, line * 20) == 0.0
