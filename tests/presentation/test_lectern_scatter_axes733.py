"""#733: scatter axes step like PowerPoint, draw their tick marks, and key the legend by marker."""

from __future__ import annotations

from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.presentation.chart.io import parse_chart_xml
from atboffice.modules.presentation.chart.painter import ChartPainter
from atboffice.modules.presentation.chart.renderers.scatter_bubble import scatter_marker
from atboffice.modules.presentation.chart.scale import scale

NS_C = "http://schemas.openxmlformats.org/drawingml/2006/chart"
NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"


def _scatter(tick: str = "out") -> str:
    pts = "".join(f'<c:pt idx="{i}"><c:v>{v}</c:v></c:pt>' for i, v in enumerate((1, 2, 3, 4)))
    ys = "".join(
        f'<c:pt idx="{i}"><c:v>{v}</c:v></c:pt>' for i, v in enumerate((8.2, 3.2, 1.4, 1.2))
    )
    return (
        f'<c:chartSpace xmlns:c="{NS_C}" xmlns:a="{NS_A}"><c:chart><c:plotArea><c:layout/>'
        '<c:scatterChart><c:scatterStyle val="lineMarker"/><c:varyColors val="0"/>'
        '<c:ser><c:idx val="0"/><c:order val="0"/><c:tx><c:v>Sales</c:v></c:tx>'
        '<c:spPr><a:ln w="28575"><a:noFill/></a:ln></c:spPr>'
        f'<c:xVal><c:numLit><c:ptCount val="4"/>{pts}</c:numLit></c:xVal>'
        f'<c:yVal><c:numLit><c:ptCount val="4"/>{ys}</c:numLit></c:yVal></c:ser>'
        '<c:axId val="1"/><c:axId val="2"/></c:scatterChart>'
        '<c:valAx><c:axId val="2"/><c:scaling><c:orientation val="minMax"/></c:scaling>'
        '<c:delete val="0"/><c:axPos val="l"/><c:majorGridlines/>'
        f'<c:majorTickMark val="{tick}"/><c:crossAx val="1"/></c:valAx>'
        '<c:valAx><c:axId val="1"/><c:scaling><c:orientation val="minMax"/></c:scaling>'
        f'<c:delete val="0"/><c:axPos val="b"/><c:majorTickMark val="{tick}"/>'
        '<c:crossAx val="2"/></c:valAx></c:plotArea><c:legend><c:legendPos val="r"/>'
        "</c:legend></c:chart></c:chartSpace>"
    )


def test_scatter_axes_read_their_major_tick_marks() -> None:
    chart = parse_chart_xml(_scatter("out"))
    assert chart.ax["c"]["tick"] == "out"
    assert chart.ax["v"]["tick"] == "out"
    none = parse_chart_xml(_scatter("none"))
    assert none.ax["c"]["tick"] == "none"


def test_horizontal_value_axis_steps_by_whole_units() -> None:
    horizontal = scale(1.0, 4.0, None, length=370.0, label_sz=10.0, opts={"horizontal": True})
    assert horizontal["ticks"] == [0.0, 1.0, 2.0, 3.0, 4.0, 5.0]
    vertical = scale(1.0, 4.0, None, length=370.0, label_sz=10.0)
    assert vertical["step"] < 1.0  # a vertical axis of the same length packs labels closer


def test_scatter_legend_key_is_the_series_marker() -> None:
    chart = parse_chart_xml(_scatter())
    assert scatter_marker(chart.series[0], 0) == "diamond"


def _paint(chart) -> QImage:
    img = QImage(500, 300, QImage.Format.Format_ARGB32)
    img.fill(QColor("#FFFFFF"))
    p = QPainter(img)
    ChartPainter.paint_chart(p, chart, QRectF(0, 0, 500, 300))
    p.end()
    return img


def _ink(img: QImage) -> int:
    return sum(
        1
        for y in range(img.height())
        for x in range(img.width())
        if QColor(img.pixel(x, y)).lightness() < 200
    )


def test_out_tick_marks_add_ink_below_and_left_of_the_axes(qapp) -> None:
    with_ticks = _ink(_paint(parse_chart_xml(_scatter("out"))))
    without = _ink(_paint(parse_chart_xml(_scatter("none"))))
    assert with_ticks > without + 20


def test_legend_draws_a_diamond_not_a_square(qapp) -> None:
    img = _paint(parse_chart_xml(_scatter("none")))
    # Find the legend key: the leftmost coloured pixels right of the plot.
    blue = [
        (x, y)
        for x in range(400, 500)
        for y in range(img.height())
        if (c := QColor(img.pixel(x, y))).blue() > 150 and c.red() < 120
    ]
    assert blue
    xs = [x for x, _ in blue]
    ys = [y for _, y in blue]
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    corner = (min(xs), min(ys))
    # A diamond leaves its bounding box's corners empty; a square fills them.
    assert corner not in set(blue)
    assert any(abs(x - cx) <= 1 and abs(y - cy) <= 1 for x, y in blue)
