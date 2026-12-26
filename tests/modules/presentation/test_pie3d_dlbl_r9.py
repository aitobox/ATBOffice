# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""3-D pies, labels typed in by hand and labels of narrow slices (#1057)."""

from __future__ import annotations

import math
import zipfile
from pathlib import Path

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.presentation.chart.io import chart_to_xml, parse_chart_xml
from atboffice.modules.presentation.chart.model import ChartData, SeriesData, view3d_after
from atboffice.modules.presentation.chart.renderers import pie_doughnut
from atboffice.modules.presentation.chart.renderers.common import slice_color
from atboffice.modules.presentation.chart.renderers.pie_doughnut import draw_pie_doughnut

FIXTURE = (
    Path(__file__).parents[2]
    / "docs/excel/craft/libreoffice__2e886dfb3526__orderOfCNumFmtElements.xlsx"
)
BOUNDS = QRectF(0, 0, 480, 400)
TEXTS = [
    "Промышленные потребители;  22,7млрд.кВтч;  67,3%",
    "Сельхоз. потребители; 0,1 млрд.кВтч; 0,31%",
    "муниципалитеты,  бюджетные организации; 0,16 млрд кВтч; 0,47%",
    "население; 0,71млрд.кВтч; 2,12%",
    "ТСО; 10 млрд.кВтч; 29%",
]


@pytest.fixture
def chart() -> ChartData:
    with zipfile.ZipFile(FIXTURE) as z:
        return parse_chart_xml(z.read("xl/charts/chart1.xml"), worksheet_defaults=True)


def _render(chart: ChartData, monkeypatch) -> tuple[QImage, list]:
    """The painted pie and its labels as they were placed."""
    placed: list = []
    real = pie_doughnut._draw_labels

    def spy(painter, labels, *args) -> None:
        real(painter, labels, *args)
        placed.extend(labels)

    monkeypatch.setattr(pie_doughnut, "_draw_labels", spy)
    image = QImage(480, 400, QImage.Format.Format_ARGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    draw_pie_doughnut(painter, chart, BOUNDS.adjusted(15, 15, -15, -15), BOUNDS)
    painter.end()
    return image, placed


def _pie(vals, **more) -> ChartData:
    series = SeriesData(name="s", vals=vals, expl=more.pop("expl", 0.0), lbl=more.pop("lbl", None))
    return ChartData(kind="pie", cats=[str(v) for v in vals], series=[series], **more)


def _coloured_box(image: QImage) -> tuple[int, int]:
    """Width and height of everything that is not white."""
    seen = [
        (x, y)
        for x in range(0, image.width(), 2)
        for y in range(0, image.height(), 2)
        if image.pixelColor(x, y) != QColor("white")
    ]
    xs, ys = [x for x, _ in seen], [y for _, y in seen]
    return max(xs) - min(xs), max(ys) - min(ys)


# ---------------------------------------------------------------- reading


def test_view_explosion_and_texts_are_read(chart) -> None:
    assert chart.kind == "pie"
    assert chart.view3d["rotX"] == 70 and chart.view3d["rotY"] == 0
    series = chart.series[0]
    assert series.expl == 25
    points = series.lbl["pts"]
    assert [points[str(i)]["text"] for i in range(5)] == TEXTS
    assert points["0"]["dx"] == pytest.approx(-0.216, abs=1e-3)
    assert points["0"]["dy"] == pytest.approx(-0.4539, abs=1e-3)
    assert "dx" not in points["4"]


def test_label_text_is_not_the_name_of_the_series() -> None:
    with zipfile.ZipFile(FIXTURE) as z:
        chart = parse_chart_xml(z.read("xl/charts/chart2.xml"), worksheet_defaults=True)
    assert chart.series[0].name == "Series 1"
    assert chart.title == ""


def test_3d_pie_survives_writing(chart) -> None:
    xml = chart_to_xml(chart)
    assert "<c:pie3DChart>" in xml and '<c:rotX val="70"/>' in xml
    again = parse_chart_xml(xml.encode())
    assert again.view3d["rotX"] == 70 and not again.view3d.get("rAngAx")
    assert again.series[0].expl == 25
    for index, point in chart.series[0].lbl["pts"].items():
        assert again.series[0].lbl["pts"][index].items() >= point.items()
    assert again.series[0].lbl["leader"] is True
    assert "<c:pieChart>" in chart_to_xml(_pie([1.0, 2.0]))


def test_model_keeps_it_through_its_dictionary(chart) -> None:
    again = ChartData.from_dict(chart.to_dict())
    assert (again.view3d, again.series[0].expl) == (chart.view3d, 25)
    assert again.series[0].lbl == chart.series[0].lbl


def test_view_of_a_pie_is_not_given_to_columns() -> None:
    view = {"rotX": 70}
    assert view3d_after(view, "pie", "col") is None
    assert view3d_after(view, "pie", "pie") == view
    assert view3d_after(view, "col", "bar") == view


# ---------------------------------------------------------------- painting


def test_every_slice_has_its_label_clear_of_the_others(chart, monkeypatch) -> None:
    _image, labels = _render(chart, monkeypatch)
    assert [" ".join(lb.lines).split() for lb in labels] == [t.split() for t in TEXTS]
    for i, one in enumerate(labels):
        assert BOUNDS.contains(one.rect)
        for other in labels[i + 1 :]:
            assert not one.rect.intersects(other.rect), (one.lines, other.lines)
    # Moved by hand onto its slice; the narrow slices have theirs beside the pie.
    assert labels[0].slice.path.contains(labels[0].rect.center())
    assert all(lb.outside and not lb.slice.path.contains(lb.rect.center()) for lb in labels[1:4])
    assert not labels[4].outside


def test_3d_pie_is_flattened_and_has_an_edge(monkeypatch) -> None:
    def shape(rot_x: float) -> float:
        view = {"rotX": rot_x, "rotY": 0}
        w, h = _coloured_box(_render(_pie([1.0, 1.0], view3d=view), monkeypatch)[0])
        return h / w

    # The height of the ellipse and, below it, the edge of the disc.
    for rot_x in (30, 70):
        a = math.radians(rot_x)
        assert shape(rot_x) == pytest.approx(math.sin(a) + 0.11 * math.cos(a), abs=0.03)

    chart = _pie([1.0, 1.0], view3d={"rotX": 30, "rotY": 0})
    image, _ = _render(chart, monkeypatch)
    column = [image.pixelColor(300, y) for y in range(400)]
    painted = [c for c in column if c != QColor("white")]
    assert painted[-3].lightness() < slice_color(chart, 0).lightness() - 20


def test_exploded_slices_stand_apart(monkeypatch) -> None:
    whole, _ = _render(_pie([1.0, 1.0]), monkeypatch)
    apart, _ = _render(_pie([1.0, 1.0], expl=25.0), monkeypatch)
    gap = [apart.pixelColor(x, 200) for x in range(225, 256)]
    assert all(c == QColor("white") for c in gap)
    assert whole.pixelColor(230, 200) != QColor("white")


def test_turned_3d_pie_starts_elsewhere(monkeypatch) -> None:
    view = {"rotX": 80, "rotY": 90}
    chart = _pie([1.0, 1.0], view3d=view)
    image, _ = _render(chart, monkeypatch)
    assert image.pixelColor(240, 260) == slice_color(chart, 0)
    assert image.pixelColor(240, 130) == slice_color(chart, 1)


def test_narrow_slices_are_labelled_outside(monkeypatch) -> None:
    chart = _pie([90.0, 2.0, 2.0, 2.0, 4.0], labels=True, lbl_kind="percent")
    _image, labels = _render(chart, monkeypatch)
    assert [lb.lines for lb in labels] == [["90%"], ["2%"], ["2%"], ["2%"], ["4%"]]
    assert [lb.outside for lb in labels] == [False, True, True, True, True]
    for i, one in enumerate(labels):
        assert not any(one.rect.intersects(other.rect) for other in labels[i + 1 :])


def test_labels_told_to_stay_inside_do(monkeypatch) -> None:
    lbl = {"show": True, "kind": "percent", "pos": "ctr"}
    _image, labels = _render(_pie([97.0, 3.0], lbl=lbl), monkeypatch)
    assert [lb.outside for lb in labels] == [False, False]


def test_no_labels_unless_asked_for(monkeypatch) -> None:
    assert _render(_pie([97.0, 3.0]), monkeypatch)[1] == []


def test_label_placed_from_the_edge_of_the_chart(monkeypatch) -> None:
    point = {"show": True, "kind": "percent", "dx": 0.1, "dy": 0.2, "edge": True}
    lbl = {"show": True, "kind": "percent", "pts": {"0": point}}
    chart = _pie([1.0, 1.0], lbl=lbl)
    _image, labels = _render(chart, monkeypatch)
    assert (labels[0].rect.x(), labels[0].rect.y()) == pytest.approx((48, 80))
    again = parse_chart_xml(chart_to_xml(chart).encode())
    assert again.series[0].lbl["pts"]["0"].items() >= point.items()
