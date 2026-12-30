# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1292: labels a person moved keep off the chart's frame, and wide ones are broken."""

from __future__ import annotations

from pathlib import Path

import pytest
from lxml import etree
from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QColor, QFont, QImage, QPainter

from atboffice.modules.presentation.chart.model import ChartData, SeriesData
from atboffice.modules.presentation.chart.painter import ChartPainter
from atboffice.modules.presentation.chart.point_format import (
    label_for,
    labels_xml,
    parse_labels,
)
from atboffice.modules.presentation.chart.renderers import line_area
from atboffice.modules.presentation.chart.renderers.line_area import _label_center
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx

FIXTURE = Path(__file__).parents[2] / "docs/excel/craft/libreoffice__0e6f0405af00__tdf134553.xlsx"
BOUNDS = QRectF(0, 0, 512, 260)  # as wide as in Excel's picture
NS = {
    "c": "http://schemas.openxmlformats.org/drawingml/2006/chart",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
}


@pytest.fixture
def texts(monkeypatch: pytest.MonkeyPatch) -> dict[str, QRectF]:
    """The labels painted and the room each takes."""
    out: dict[str, QRectF] = {}
    draw, measure = line_area.draw_label, line_area.label_size
    sizes: list[tuple[float, float]] = []

    def size(font, lines):
        sizes.append(measure(font, lines))
        return sizes[-1]

    def label(painter, fmt, at, text, *rest):
        w, h = sizes[-1]
        out[text] = QRectF(at.x() - w / 2, at.y() - h / 2, w, h)
        draw(painter, fmt, at, text, *rest)

    monkeypatch.setattr(line_area, "label_size", size)
    monkeypatch.setattr(line_area, "draw_label", label)
    return out


def _paint(chart: ChartData, bounds: QRectF = BOUNDS) -> QImage:
    image = QImage(bounds.size().toSize(), QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    ChartPainter.paint_chart(painter, chart, bounds)
    painter.end()
    return image


def _sample() -> ChartData:
    (drawing,) = read_xlsx(FIXTURE).sheets[0].drawings
    return ChartData.from_dict(drawing.chart_data)


def _chart(**moved) -> ChartData:
    lbl = {"show": True, "kind": "category", "pts": {"0": {"show": True, **moved}}}
    lbl["pts"]["0"]["kind"] = "category"
    series = [SeriesData(name="S", vals=[2.0, 3.0], lbl=lbl)]
    cats = ["a label with a good many words in it", "another label with many words in it"]
    return ChartData(kind="line", cats=cats, series=series, legend="none")


def test_the_labels_of_the_sample_are_as_in_excel(qapp, texts) -> None:
    _paint(_sample())
    assert list(texts) == ["First data point, 2", "Second data point,\n3", "Third data point, 8"]
    assert BOUNDS.right() - texts["Third data point, 8"].right() == pytest.approx(8.0)


@pytest.mark.parametrize(
    ("dx", "dy", "side"), [(0.9, 0, "r"), (-0.9, 0, "l"), (0, 0.9, "b"), (0, -0.9, "t")]
)
def test_a_label_keeps_off_the_edge_it_would_pass(dx: float, dy: float, side: str) -> None:
    at = _label_center({"dx": dx, "dy": dy}, QPointF(250, 130), (60, 20), BOUNDS)
    room = {
        "r": BOUNDS.right() - at.x() - 30,
        "l": at.x() - 30,
        "b": BOUNDS.bottom() - at.y() - 10,
        "t": at.y() - 10,
    }
    assert room[side] == pytest.approx(8.0)


def test_a_label_well_inside_is_where_the_file_puts_it() -> None:
    fmt = {"pos": "ctr", "dx": 0.1, "dy": 0.1}
    at = _label_center(fmt, QPointF(250, 130), (60, 20), BOUNDS)
    assert (at.x(), at.y()) == pytest.approx((250 + 51.2, 130 + 26))


@pytest.mark.parametrize(("size", "x"), [(500, 256), (512, 256), (600, 300)])
def test_a_label_as_wide_as_the_chart_starts_inside_it(size: float, x: float) -> None:
    at = _label_center({"dx": 0.3}, QPointF(250, 130), (size, 20), BOUNDS)
    assert at.x() == pytest.approx(x)


def test_only_moved_labels_are_broken(qapp, texts) -> None:
    _paint(_chart(dx=0.05, dy=0.05))
    moved, still = texts
    assert "\n" in moved and "\n" not in still
    assert texts[moved].width() <= 0.2 * BOUNDS.width()


def test_wrap_none_keeps_a_moved_label_on_one_line(qapp, texts) -> None:
    _paint(_chart(dx=0.05, dy=0.05, nowrap=True))
    assert not any("\n" in text for text in texts)


def _labels(body: str) -> etree._Element:
    return etree.fromstring(
        f'<c:dLbls xmlns:c="{NS["c"]}" xmlns:a="{NS["a"]}"><c:txPr><a:bodyPr {body}/><a:p><a:pPr>'
        '<a:defRPr sz="900"/></a:pPr></a:p></c:txPr><c:showVal val="1"/></c:dLbls>'
    )


def test_wrap_none_is_read_and_written() -> None:
    fmt = parse_labels(_labels('wrap="none"'), NS, lambda _el: "")
    assert fmt is not None and fmt["nowrap"] is True
    for body in ('wrap="square"', ""):
        assert "nowrap" not in (parse_labels(_labels(body), NS, lambda _el: "") or {})
    series = SeriesData(name="S", vals=[1.0], lbl=fmt)
    chart = ChartData(kind="line", cats=["a"], series=[series])
    assert '<a:bodyPr wrap="none"/>' in labels_xml(chart, series)
    del fmt["nowrap"]
    assert "wrap" not in labels_xml(chart, series)


def test_a_label_keeps_its_blank_lines_and_leading_spaces(qapp) -> None:
    font = QFont("Arial", 9)
    fmt = {"dx": 0.1}
    assert line_area._label_lines(fmt, "A\n\n  B", font, BOUNDS) == ["A", "", "  B"]


def test_a_label_may_wrap_where_the_others_do_not() -> None:
    labels = _labels('wrap="none"')
    for i, body in enumerate(('<a:bodyPr wrap="square"/>', "<a:bodyPr/>")):
        labels.insert(
            i,
            etree.fromstring(
                f'<c:dLbl xmlns:c="{NS["c"]}" xmlns:a="{NS["a"]}"><c:idx val="{i}"/>'
                f'<c:txPr>{body}</c:txPr><c:showVal val="1"/></c:dLbl>'
            ),
        )
    fmt = parse_labels(labels, NS, lambda _el: "")
    assert fmt is not None
    series = SeriesData(name="S", vals=[1.0, 2.0], lbl=fmt)
    chart = ChartData(kind="line", cats=["a", "b"], series=[series])
    assert [bool(label_for(chart, series, i).get("nowrap")) for i in (0, 1)] == [False, True]
