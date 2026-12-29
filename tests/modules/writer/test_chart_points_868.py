# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Per-point colours, labels and transparent areas of charts embedded in Word files (#868)."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.presentation.chart.io import chart_to_xml, parse_chart_xml
from atboffice.modules.presentation.chart.model import ChartData, SeriesData
from atboffice.modules.presentation.chart.painter import ChartPainter
from atboffice.modules.presentation.chart.point_format import label_for
from atboffice.modules.presentation.chart.renderers.common import label_text
from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.layout.table_layout import layout_table
from atboffice.modules.writer.models.drawing import ChartItem

FIXTURE = (
    Path(__file__).resolve().parents[2]
    / "docs/word/craft/libreoffice__02220d7bc652__floattable-overlap-cell.docx"
)
GREEN, RED = "#92d050", "#ff0000"


@pytest.fixture
def doc(qapp):
    return read_docx(FIXTURE)


@pytest.fixture
def chart_item(doc) -> ChartItem:
    table = doc.main.blocks[1]
    return next(
        r for p in table.rows[0].cells[0].blocks for r in p.runs if isinstance(r, ChartItem)
    )


def _paint(chart: ChartData, w: int = 300, h: int = 160) -> QImage:
    image = QImage(w, h, QImage.Format.Format_ARGB32)
    image.fill(QColor("#123456"))
    painter = QPainter(image)
    ChartPainter.paint_chart(painter, chart, QRectF(0, 0, w, h))
    painter.end()
    return image


def _columns_of(image: QImage, color: str) -> set[int]:
    return {
        x
        for x in range(image.width())
        for y in range(image.height())
        if image.pixelColor(x, y).name() == color
    }


def test_chart_point_colors_and_percent_labels_are_read(chart_item):
    chart = chart_item.chart
    s = chart.series[0]
    assert {i: c.lower() for i, c in s.point_colors.items()} == {0: GREEN, 1: RED}
    assert chart.labels and chart.lbl_kind == "percent"
    texts = []
    for i, v in enumerate(s.vals):
        fmt = label_for(chart, s, i)
        assert fmt["sz"] == 16.0 and fmt["b"] and fmt["face"] == "Times New Roman"
        assert fmt["color"].lower() == "#ffffff"
        texts.append(label_text(chart, s, i, v, v / sum(s.vals) * 100, fmt["kind"]))
    assert texts == ["80%", "20%"]


def test_chart_slices_and_legend_keys_share_the_point_color(chart_item):
    image = _paint(chart_item.chart)
    legend = chart_item.chart.legend_layout["x"] * image.width()  # as the file has it (#1260)
    for color in (GREEN, RED):
        cols = _columns_of(image, color)
        assert min(cols) < 150, "slice"
        assert legend < max(cols) < legend + 24, "legend key"
        assert not any(legend - 5 < x < legend for x in cols), "the slices end before the legend"


def test_chart_pie_without_point_colors_matches_its_legend(qapp):
    chart = ChartData(
        kind="pie", cats=["a", "b"], series=[SeriesData(name="s", vals=[1.0, 1.0])], legend="r"
    )
    image = _paint(chart)
    for color in ("#4f81bd", "#c0504d"):
        cols = _columns_of(image, color)
        assert min(cols) < 150 and max(cols) > 200


def test_chart_area_without_a_fill_is_transparent(chart_item):
    assert chart_item.chart.bg is None
    assert _paint(chart_item.chart).pixelColor(2, 2).name() == "#123456"


def test_chart_row_grows_to_hold_the_wrapped_chart(doc, chart_item):
    table = doc.main.blocks[1]
    tl = layout_table(table, container_width=500.0, doc=doc)
    cell = tl.rows[0].cells[0]
    index = next(i for i, p in enumerate(table.rows[0].cells[0].blocks) if chart_item in p.runs)
    bottom = cell.block_tops[index] + chart_item.float_pr.pos_v.offset + chart_item.height
    assert tl.rows[0].height >= bottom


def test_chart_points_and_labels_survive_a_rebuild(chart_item):
    again = parse_chart_xml(chart_to_xml(chart_item.chart), implicit_fill=False)
    before, after = chart_item.chart.series[0], again.series[0]
    assert after.point_colors == before.point_colors
    assert again.labels and again.lbl_kind == "percent"
    assert [label_for(again, after, i) for i in (0, 1)] == [
        label_for(chart_item.chart, before, i) for i in (0, 1)
    ]
    assert ChartData.from_dict(again.to_dict()).series[0].point_colors == before.point_colors


def test_chart_labels_of_one_series_stay_on_that_series():
    chart = ChartData(
        kind="col",
        cats=["a", "b"],
        series=[
            SeriesData(name="x", vals=[1.0, 2.0], lbl={"show": True, "kind": "category+value"}),
            SeriesData(name="y", vals=[3.0, 4.0]),
        ],
    )
    again = parse_chart_xml(chart_to_xml(chart))
    assert not again.labels
    fmt = label_for(again, again.series[0], 1)
    assert label_text(again, again.series[0], 1, 2.0, kind=fmt["kind"]) == "b, 2"
    assert label_for(again, again.series[1], 0) is None


def test_chart_deleted_point_label_stays_hidden():
    s = SeriesData(name="x", vals=[1.0, 2.0], lbl={"pts": {"1": {"show": False}}})
    chart = ChartData(kind="pie", cats=["a", "b"], series=[s], labels=True)
    again = parse_chart_xml(chart_to_xml(chart))
    assert label_for(again, again.series[0], 0) is not None
    assert label_for(again, again.series[0], 1) is None
    again.labels = False  # the switch of the chart dialogs hides them all
    assert label_for(again, again.series[0], 0) is None


@pytest.mark.parametrize("kind", ["col", "bar", "colStacked", "barStacked", "line", "doughnut"])
def test_chart_kinds_paint_labels(qapp, kind):
    s = SeriesData(name="x", vals=[3.0, 2.0], color="#4F81BD", point_colors={1: "#00FF00"})
    chart = ChartData(kind=kind, cats=["a", "b"], series=[s], legend="none")
    plain = _paint(chart)
    chart.labels = True
    assert _paint(chart) != plain
    if kind != "line":
        assert _columns_of(plain, "#00ff00")
