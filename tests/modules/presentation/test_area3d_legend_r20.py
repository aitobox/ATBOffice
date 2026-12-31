# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Stacked 3-D area charts and the legend of stacked areas (#1323)."""

from __future__ import annotations

from typing import Any

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.presentation.chart import painter as painter_module
from atboffice.modules.presentation.chart.io import chart_to_xml, parse_chart_xml
from atboffice.modules.presentation.chart.model import ChartData, SeriesData, view3d_after
from atboffice.modules.presentation.chart.painter import ChartPainter
from atboffice.modules.presentation.chart.renderers.deep_areas import draws_deep_areas

RED, BLUE = "#FF0000", "#0000FF"
VIEW = {"rotX": 15.0, "rotY": 20.0, "depth": 100.0, "rAngAx": False, "perspective": 30.0}


def _chart(kind: str = "areaStacked", view: dict[str, Any] | None = VIEW, **kw: Any) -> ChartData:
    return ChartData(
        kind=kind,
        cats=["a", "b", "c"],
        series=[
            SeriesData(name="One", vals=[30.0, 30.0, 10.0], color=RED),
            SeriesData(name="Two", vals=[10.0, 10.0, 30.0], color=BLUE),
        ],
        view3d=dict(view) if view else None,
        **{"legend": "none", **kw},
    )


def _paint(chart: ChartData) -> QImage:
    image = QImage(400, 300, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    ChartPainter.paint_chart(painter, chart, QRectF(0, 0, 400, 300))
    painter.end()
    return image


def _spots(image: QImage, name: str) -> list[tuple[int, int]]:
    color = QColor(name)
    return [(x, y) for y in range(300) for x in range(400) if image.pixelColor(x, y) == color]


def _legend(monkeypatch: pytest.MonkeyPatch, chart: ChartData) -> list[str]:
    seen: list[str] = []
    real = painter_module.draw_legend

    def spy(painter: Any, items: Any, *args: Any, **kwargs: Any) -> Any:
        seen.extend(item[0] for item in items)
        return real(painter, items, *args, **kwargs)

    monkeypatch.setattr(painter_module, "draw_legend", spy)
    _paint(chart)
    return seen


def _xml(
    grouping: str = "stacked", view: str = '<c:perspective val="30"/>', tag: str = "3D"
) -> str:
    flat = chart_to_xml(_chart(view=None))
    flat = flat.decode() if isinstance(flat, bytes) else flat
    flat = flat.replace('<c:grouping val="stacked"/>', f'<c:grouping val="{grouping}"/>')
    flat = flat.replace("c:areaChart>", f"c:area{tag}Chart>")
    return flat.replace("<c:plotArea>", f"<c:view3D>{view}</c:view3D><c:plotArea>", 1)


@pytest.mark.parametrize("kind", ["areaStacked", "areaPct"])
@pytest.mark.parametrize(("pos", "turned"), [("r", True), ("l", True), ("b", False)])
def test_the_legend_beside_stacked_areas_starts_at_the_top_one(
    qapp: Any, monkeypatch: pytest.MonkeyPatch, kind: str, pos: str, turned: bool
) -> None:
    names = _legend(monkeypatch, _chart(kind, view=None, legend=pos))
    assert names == (["Two", "One"] if turned else ["One", "Two"])


def test_plain_areas_keep_the_order_of_the_file(qapp: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    assert _legend(monkeypatch, _chart("area", view=None, legend="r")) == ["One", "Two"]


@pytest.mark.parametrize(
    ("grouping", "kind"), [("stacked", "areaStacked"), ("percentStacked", "areaPct")]
)
def test_the_view_is_read_and_written(grouping: str, kind: str) -> None:
    chart = parse_chart_xml(_xml(grouping))
    assert (chart.kind, chart.view3d) == (kind, VIEW)
    assert draws_deep_areas(chart)
    written = chart_to_xml(chart)
    text = written.decode() if isinstance(written, bytes) else written
    assert "<c:area3DChart>" in text and "<c:view3D>" in text
    again = parse_chart_xml(text)
    assert (again.kind, again.view3d) == (kind, VIEW)


def test_flat_and_deep_ones_have_no_view() -> None:
    assert parse_chart_xml(_xml(tag="")).view3d is None
    assert parse_chart_xml(_xml("standard")).view3d is None


def test_the_areas_have_a_top_and_the_front_is_turned(qapp: Any) -> None:
    image = _paint(_chart())
    red, blue = _spots(image, RED), _spots(image, BLUE)
    assert red and blue
    top = [QColor(BLUE).blue() * 0.75 - 2, QColor(BLUE).blue() * 0.75 + 2]
    shaded = [
        c
        for y in range(300)
        for x in range(400)
        if (c := image.pixelColor(x, y)).red() == 0 and top[0] <= c.blue() <= top[1]
    ]
    assert len(shaded) > 50
    # The right side is nearer, so the foot of the front runs down toward it.
    foot = {x: max(y for px, y in red if px == x) for x in {p[0] for p in red}}
    assert foot[max(foot) - 5] > foot[min(foot) + 5] + 5


def test_a_view_turned_the_other_way_has_its_values_on_the_right(qapp: Any) -> None:
    left = _spots(_paint(_chart()), RED)
    right = _spots(_paint(_chart(view={**VIEW, "rotY": 340.0})), RED)
    assert min(p[0] for p in right) < min(p[0] for p in left)
    assert max(p[0] for p in right) < max(p[0] for p in left)


@pytest.mark.parametrize(
    "changes",
    [
        {"view": None},
        {"view": {"rotX": 15, "rotY": 20, "depth": 100}},
        {"view": {**VIEW, "rotY": 180.0}},
        {"kind": "area"},
        {"data_table": True},
    ],
    ids=["flat", "right angles", "from behind", "standard", "data table"],
)
def test_other_area_charts_are_drawn_flat(qapp: Any, changes: dict[str, Any]) -> None:
    chart = _chart(**changes)
    assert not draws_deep_areas(chart)
    assert _paint(chart) == _paint(_chart(**{**changes, "view": None}))


@pytest.mark.parametrize(
    "vals", [[0.0, 0.0, 0.0], [-5.0, 5.0, -5.0], [float("nan"), 1.0, 2.0], [1.0]]
)
@pytest.mark.parametrize("kind", ["areaStacked", "areaPct"])
def test_odd_values_do_not_fail(qapp: Any, kind: str, vals: list[float]) -> None:
    chart = _chart(kind)
    chart.series[0].vals = vals
    assert _spots(_paint(chart), BLUE)


def test_long_names_fit_into_the_chart(qapp: Any) -> None:
    chart = _chart()
    chart.cats = ["a very long category name indeed"] * 3
    assert _spots(_paint(chart), RED)


def test_a_new_type_has_no_view_of_areas() -> None:
    assert view3d_after(VIEW, "areaStacked", "col") is None
    assert view3d_after(VIEW, "col", "areaStacked") is None
    assert view3d_after(VIEW, "areaStacked", "area") is None
    assert view3d_after(VIEW, "areaStacked", "areaPct") == VIEW
    assert view3d_after(VIEW, "col", "area") == VIEW  # drawn flat, and there for columns again
