# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Crop, Remove Background, Picture Layout; trendlines, error bars, 3-D walls, Move Chart."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QBuffer, QIODevice, QRect, QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.presentation.chart.analysis import error_amounts, trend_function
from atboffice.modules.presentation.chart.io import chart_to_xml, parse_chart_xml
from atboffice.modules.presentation.chart.model import ChartData, SeriesData
from atboffice.modules.presentation.chart.painter import ChartPainter
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.floating_object import (
    AnchorType,
    FloatingObject,
    object_sheet_rect,
)
from tests.spreadsheet.ledger_command_helpers import Book


def _png() -> bytes:
    """100 x 80, white round a red square; the left half of the square is blue."""
    image = QImage(100, 80, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    painter.fillRect(QRect(30, 20, 40, 40), QColor("red"))
    painter.fillRect(QRect(30, 20, 20, 40), QColor("blue"))
    painter.end()
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(buffer.data())


def _book(obj: FloatingObject) -> Book:
    book = Book()
    book.sheet().drawings.append(obj)
    return book


def _picture() -> Book:
    obj = FloatingObject(id=1, name="Logo", kind="image", image_data=_png())
    obj.anchor_type, obj.abs_rect = AnchorType.ABSOLUTE, (100, 50, 200, 160)
    return _book(obj)


def _rect(book: Book) -> tuple[int, ...]:
    return tuple(object_sheet_rect(book.sheet().drawings[0], book.sheet().geometry))


# ---------------------------------------------------------------- pictures


def test_crop_cuts_pixels_and_keeps_the_scale(qapp) -> None:
    book = _picture()
    book.ok("ledger.picture.crop", object_id=1, left=30, top=25, right=30)
    obj = book.sheet().drawings[0]
    image = QImage.fromData(obj.image_data)
    assert (image.width(), image.height()) == (40, 60)
    assert image.pixelColor(2, 2) == QColor("blue")
    assert _rect(book) == (160, 90, 80, 120)

    book.ok("ledger.picture.crop", object_id=1, left=50)  # from the whole picture again
    assert _rect(book) == (200, 50, 100, 160)
    assert QImage.fromData(obj.image_data).width() == 50
    book.ok("ledger.picture.adjust", object_id=1, brightness=20)
    assert QImage.fromData(book.sheet().drawings[0].image_data).width() == 50  # still cropped
    book.ok("ledger.picture.reset", object_id=1)
    assert _rect(book) == (100, 50, 200, 160)
    assert book.sheet().drawings[0].image_data == _png()
    book.undo()
    assert _rect(book) == (200, 50, 100, 160)


@pytest.mark.parametrize("sides", [{"left": -1}, {"left": 60, "right": 40}, {"top": 100}])
def test_crop_refuses_to_leave_nothing(qapp, sides) -> None:
    book = _picture()
    assert book.error("ledger.picture.crop", object_id=1, **sides)["code"] == "invalid_params"
    assert _rect(book) == (100, 50, 200, 160)


def test_remove_background_and_put_it_back(qapp) -> None:
    book = _picture()
    book.ok("ledger.picture.adjust", object_id=1, remove_background=True)
    image = QImage.fromData(book.sheet().drawings[0].image_data)
    assert image.pixelColor(3, 3).alpha() == 0
    assert image.pixelColor(60, 40).alpha() == 255
    book.ok("ledger.picture.adjust", object_id=1, remove_background=False)
    assert book.sheet().drawings[0].image_data == _png()


@pytest.mark.parametrize("layout", ["below", "overlay", "right"])
def test_picture_layout_groups_the_picture_with_a_caption(qapp, layout: str) -> None:
    book = _picture()
    book.ok("ledger.picture.caption", object_id=1, layout=layout, text="Our logo")
    (group,) = read_xlsx(write_xlsx(book.workbook)).sheets[0].drawings
    assert group.kind == "group"
    picture, caption = sorted(group.children, key=lambda o: o.kind)
    assert (picture.kind, caption.kind, caption.text) == ("image", "textbox", "Our logo")
    x, y, w, h = _rect(book)
    assert (x, y) == (100, 50)
    assert (w > 200, h > 160) == (layout == "right", layout == "below")
    book.undo()
    assert [o.kind for o in book.sheet().drawings] == ["image"]


# ------------------------------------------------------------------ charts


def _chart(kind: str = "col", **more) -> ChartData:
    return ChartData(
        kind=kind,
        cats=["a", "b", "c", "d"],
        series=[SeriesData(name="s", vals=[1.0, 3.0, 5.0, 7.0], color="#00FF00")],
        legend="none",
        **more,
    )


def _chart_book(chart: ChartData) -> Book:
    obj = FloatingObject(id=1, name="Chart 1", kind="chart", chart_data=chart.to_dict())
    obj.to_point.col, obj.to_point.row = 6, 15
    return _book(obj)


def _saved_chart(book: Book) -> ChartData:
    sheets = read_xlsx(write_xlsx(book.workbook)).sheets
    (data,) = [o.chart_data for s in sheets for o in s.drawings]
    return ChartData.from_dict(data)


def _paint(chart: ChartData) -> QImage:
    image = QImage(400, 300, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    ChartPainter.paint_chart(painter, chart, QRectF(0, 0, 400, 300))
    painter.end()
    return image


def test_trendline_and_error_bars_are_saved_and_undone() -> None:
    book = _chart_book(_chart())
    book.ok("ledger.chart.format", object_id=1, trendline="polynomial", error_bars="percentage")
    (series,) = _saved_chart(book).series
    assert series.trend == "poly"
    assert series.err == {"type": "percentage", "val": 5.0}
    book.ok("ledger.chart.format", object_id=1, trendline="none", error_bars="none")
    (series,) = _saved_chart(book).series
    assert (series.trend, series.err) == ("", None)
    book.undo()
    assert _saved_chart(book).series[0].trend == "poly"


@pytest.mark.parametrize("kind", ["pie", "colStacked", "radar"])
def test_chart_types_without_trendlines_refuse_them(kind: str) -> None:
    book = _chart_book(_chart(kind))
    assert book.error("ledger.chart.format", object_id=1, trendline="linear")["code"]
    assert book.error("ledger.chart.format", object_id=1, error_bars="percentage")["code"]


def test_trendline_elements_are_in_schema_order() -> None:
    chart = _chart("scatter", labels=True)
    chart.series[0].trend, chart.series[0].err = "movingAvg", {"type": "stdErr"}
    xml = chart_to_xml(chart)
    marks = [xml.index(t) for t in ("<c:dLbls>", "<c:trendline>", "<c:errBars>", "<c:xVal>")]
    assert marks == sorted(marks)
    assert '<c:errDir val="y"/>' in xml
    again = parse_chart_xml(xml).series[0]
    assert (again.trend, again.err) == ("movingAvg", {"type": "stdErr", "val": 1.0})


@pytest.mark.parametrize(
    ("kind", "ys", "x", "expected"),
    [
        ("linear", [1.0, 3.0, 5.0], 4.0, 7.0),
        ("poly", [1.0, 4.0, 9.0, 16.0], 5.0, 25.0),
        ("exp", [2.0, 4.0, 8.0], 4.0, 16.0),
        ("power", [1.0, 4.0, 9.0], 4.0, 16.0),
    ],
)
def test_fitted_curves(kind: str, ys: list[float], x: float, expected: float) -> None:
    curve = trend_function(kind, [float(i + 1) for i in range(len(ys))], ys)
    assert curve is not None and curve(x) == pytest.approx(expected)


def test_no_curve_through_data_that_has_none() -> None:
    assert trend_function("exp", [1.0, 2.0], [0.0, 1.0]) is None
    assert trend_function("poly", [1.0, 2.0], [1.0, 2.0]) is None


def test_error_bar_amounts() -> None:
    assert error_amounts({"type": "percentage", "val": 10}, [10.0, -20.0]) == [(9, 11), (-22, -18)]
    assert (
        error_amounts({"type": "stdDev", "val": 1}, [1.0, 3.0])
        == [(pytest.approx(0.5858, abs=1e-3), pytest.approx(3.4142, abs=1e-3))] * 2
    )
    assert error_amounts({"type": "stdErr"}, [1.0]) == []


@pytest.mark.parametrize("kind", ["col", "bar", "line", "area", "scatter"])
def test_trendline_and_error_bars_change_the_picture(qapp, kind: str) -> None:
    plain = _paint(_chart(kind))
    chart = _chart(kind)
    chart.series[0].trend = "linear"
    trended = _paint(chart)
    assert trended != plain
    chart.series[0].trend, chart.series[0].err = "", {"type": "percentage", "val": 20.0}
    assert _paint(chart) not in (plain, trended)


VIEWS = [{"rotX": 15, "rotY": 20, "depth": 100}, {"rotX": 15, "rotY": 20, "persp": 30}]


@pytest.mark.parametrize("kind", ["col", "bar"])
@pytest.mark.parametrize("view", VIEWS)
def test_walls_and_floor_are_filled_and_saved(qapp, kind: str, view: dict) -> None:
    book = _chart_book(_chart(kind, view3d=view))
    book.ok("ledger.chart.format", object_id=1, wall_fill="#FF0000", floor_fill="#0000FF")
    chart = _saved_chart(book)
    assert (chart.wall["c"].upper(), chart.floor["c"].upper()) == ("#FF0000", "#0000FF")
    image = _paint(ChartData.from_dict(book.sheet().drawings[0].chart_data))
    seen = {image.pixelColor(x, y).name() for x in range(0, 400, 2) for y in range(0, 300, 2)}
    assert {"#ff0000", "#0000ff"} <= seen
    book.ok("ledger.chart.format", object_id=1, wall_fill="auto", floor_fill="none")
    chart = _saved_chart(book)
    assert (chart.wall, chart.floor) == (None, {"t": "none"})


def test_flat_charts_have_no_walls() -> None:
    assert _chart_book(_chart()).error("ledger.chart.format", object_id=1, wall_fill="#FF0000")


def test_move_chart_to_a_new_and_to_an_existing_sheet() -> None:
    book = _chart_book(_chart())
    first = book.sheet()
    first.drawings[0].chart_data["source"] = {"data_range": "=$A$1:$B$4"}
    result = book.ok("ledger.chart.move", object_id=1, to_sheet="Chart1")
    assert [s.name for s in book.workbook.sheets][-1] == "Chart1"
    assert first.drawings == []
    (moved,) = book.workbook.sheets[-1].drawings
    assert moved.id == result["object_id"]
    assert moved.chart_data["source"]["data_range"] == f"={first.name}!$A$1:$B$4"
    back = book.ok("ledger.chart.move", object_id=1, to_sheet=first.name, sheet="Chart1")
    assert back["sheet"] == first.name
    assert len(first.drawings) == 1
    book.undo()
    book.undo()
    assert len(book.workbook.sheets) == 1
    assert len(book.sheet().drawings) == 1


def test_move_chart_refuses_a_bad_sheet_name() -> None:
    book = _chart_book(_chart())
    assert book.error("ledger.chart.move", object_id=1, to_sheet="a/b")["code"]
    assert len(book.sheet().drawings) == 1


@pytest.mark.parametrize("kind", ["col", "bar"])
def test_error_bars_sit_on_the_bars_of_their_own_series(qapp, monkeypatch, kind: str) -> None:
    from atboffice.modules.presentation.chart import analysis, painter

    plots: list[QRectF] = []
    draw = analysis.draw_analysis
    monkeypatch.setattr(
        painter, "draw_analysis", lambda p, c, r: (plots.append(QRectF(r)), draw(p, c, r))
    )
    chart = _chart(kind)
    chart.series[0].vals = [4.0]
    chart.series.append(SeriesData(name="t", vals=[4.0], color="#FF0000"))
    chart.cats = ["a"]
    plain = _paint(chart)
    chart.series[0].err = {"type": "fixedVal", "val": 1.0}
    marked = _paint(chart)
    changed = [
        (x, y)
        for x in range(400)
        for y in range(300)
        if marked.pixelColor(x, y) != plain.pixelColor(x, y)
    ]
    assert changed
    middle = plots[0].center()
    # the first series is the left column, or the lower bar (#1336)
    if kind == "col":
        assert max(x for x, _y in changed) < middle.x()
    else:
        assert min(y for _x, y in changed) > middle.y()
