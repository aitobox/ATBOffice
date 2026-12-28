# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Axis titles, dense labels, line legends, own slicer styles and first scroll (#879)."""

from __future__ import annotations

import io
import zipfile

import pytest
from PySide6.QtCore import QRect, QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.presentation.chart import painter as painter_mod
from atboffice.modules.presentation.chart.io import chart_to_xml, parse_chart_xml
from atboffice.modules.presentation.chart.model import ChartData, SeriesData
from atboffice.modules.presentation.chart.painter import ChartPainter
from atboffice.modules.spreadsheet.io.xlsx_slicers import SlicerInfo, custom_slicer_styles
from atboffice.modules.spreadsheet.models.floating_object import FloatingObject
from atboffice.modules.spreadsheet.models.sheet_model import SheetDataModel
from atboffice.modules.spreadsheet.views.grid_viewport import GridViewport
from atboffice.modules.spreadsheet.views.object_painting import paint_slicer, slicer_button_rects

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def _line_chart(n: int = 44, kind: str = "lineMarkers") -> ChartData:
    chart = ChartData(
        kind=kind,
        cats=[MONTHS[i % 12] for i in range(n)],
        series=[SeriesData(name="Arabica", vals=[float(i % 7) for i in range(n)], color="#FF0000")],
        legend="r",
    )
    chart.ax = {"v": {"title": "SALES", "titleTx": {"sz": 10.5, "b": True}}}
    return chart


class _Recorder(QPainter):
    """A painter that also notes the text it draws."""

    def __init__(self, device: QImage) -> None:
        super().__init__(device)
        self.texts: list[str] = []

    def drawText(self, *args) -> None:  # noqa: N802
        self.texts.append(str(args[-1]))
        super().drawText(*args)


def _paint(chart: ChartData, w: int = 1300, h: int = 460) -> tuple[QImage, list[str]]:
    image = QImage(w, h, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter = _Recorder(image)
    ChartPainter.paint_chart(painter, chart, QRectF(0, 0, w, h))
    painter.end()
    return image, painter.texts


# ------------------------------------------------------------------ charts


def test_axis_titles_round_trip() -> None:
    chart = _line_chart(4)
    chart.ax["c"] = {"title": "Month & year", "titleTx": {"color": "#112233", "b": False}}
    again = parse_chart_xml(chart_to_xml(chart))
    assert again.ax["v"]["title"] == "SALES"
    assert again.ax["v"]["titleTx"]["sz"] == 10.5
    assert again.ax["c"]["title"] == "Month & year"
    assert again.ax["c"]["titleTx"]["color"].upper() == "#112233"
    assert again.title == ""  # the axis title is not the chart's


def test_all_caps_axis_title_and_text_sizes_are_read() -> None:
    xml = chart_to_xml(_line_chart(4)).replace('b="1"></a:defRPr>', 'b="1" cap="all"></a:defRPr>')
    xml = xml.replace(">SALES<", ">Sales<").replace(
        "</c:catAx>",
        '<c:txPr><a:bodyPr/><a:p><a:pPr><a:defRPr sz="1050"/></a:pPr></a:p></c:txPr></c:catAx>',
    )
    chart = parse_chart_xml(xml)
    assert chart.ax["v"]["title"] == "SALES"
    assert chart.ax["c"]["sz"] == 10.5


def test_axis_title_is_drawn_and_takes_room(qapp) -> None:
    _image, texts = _paint(_line_chart(6))
    assert "SALES" in texts
    bar = _line_chart(6, "bar")
    assert "SALES" in _paint(bar)[1]
    pie = _line_chart(6, "pie")
    assert "SALES" not in _paint(pie)[1]


def test_every_month_is_labelled_when_the_labels_fit(qapp) -> None:
    _image, texts = _paint(_line_chart(44))
    assert sum(t in MONTHS for t in texts) == 44
    _image, texts = _paint(_line_chart(44), w=600)
    assert 0 < sum(t in MONTHS for t in texts) < 44


def test_points_sit_over_their_labels_unless_the_axis_crosses_mid_category(
    qapp, monkeypatch
) -> None:
    def first_x(chart: ChartData) -> float:
        rects: list[QRectF] = []
        draw = painter_mod.draw_lines
        monkeypatch.setattr(
            painter_mod,
            "draw_lines",
            lambda p, c, r, *rest: (rects.append(QRectF(r)), draw(p, c, r, *rest)),
        )
        image, _ = _paint(chart)
        monkeypatch.setattr(painter_mod, "draw_lines", draw)
        red = [
            x
            for x in range(int(rects[0].left()) - 6, int(rects[0].right()))
            for y in range(int(rects[0].top()), int(rects[0].bottom()) + 4, 2)
            if image.pixelColor(x, y).red() > 200 and image.pixelColor(x, y).green() < 60
        ]
        return min(red) - rects[0].left()

    assert first_x(_line_chart(5)) > 60  # half of a wide category
    edge = _line_chart(5)
    edge.ax["v"]["midCat"] = True
    assert first_x(edge) < 6
    assert parse_chart_xml(chart_to_xml(edge)).ax["v"]["midCat"] is True


@pytest.mark.parametrize(("kind", "wide"), [("lineMarkers", True), ("line", True), ("col", False)])
def test_line_series_have_a_line_as_legend_key(qapp, kind: str, wide: bool) -> None:
    chart = _line_chart(3, kind)
    chart.series[0].vals = [0.0, 0.0, 0.0]
    image, _ = _paint(chart, 600, 300)
    # the key is the only red in the right-hand quarter of the chart
    xs = [
        x
        for x in range(500, 600)
        if any(image.pixelColor(x, y).green() < 90 for y in range(100, 200))
        and any(
            image.pixelColor(x, y).red() > 200 and image.pixelColor(x, y).green() < 90
            for y in range(100, 200)
        )
    ]
    assert (max(xs) - min(xs) > 20) is wide


def test_3d_bar_chart_shows_its_bottom_legend(qapp) -> None:
    chart = _line_chart(5, "bar")
    chart.series[0].name = "2"
    chart.view3d = {"rotX": 15, "rotY": 20, "depth": 100}
    chart.legend = "b"
    image, texts = _paint(chart, 600, 400)
    assert "2" in texts
    assert any(
        image.pixelColor(x, 400 - 32).red() > 200 > image.pixelColor(x, 368).green() + 90
        for x in range(250, 350)
    )


# ----------------------------------------------------------------- slicers

_STYLES = """<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
<dxfs count="2">
<dxf><font><color theme="0"/></font>
<border><bottom style="thin"><color theme="6"/></bottom></border></dxf>
<dxf><font><color rgb="FFEEEEEE"/></font>
<fill><patternFill><bgColor rgb="FF404040"/></patternFill></fill>
<border><left style="thin"><color theme="6"/></left></border></dxf></dxfs>
<tableStyles count="2"><tableStyle name="Mine" pivot="0" table="0" count="3">
<tableStyleElement type="wholeTable" dxfId="1"/>
<tableStyleElement type="headerRow" dxfId="0"/>
</tableStyle>
<tableStyle name="A table style">
<tableStyleElement type="wholeTable" dxfId="1"/>
</tableStyle></tableStyles>
<extLst><ext xmlns:x14="http://schemas.microsoft.com/office/spreadsheetml/2009/9/main">
<x14:dxfs count="1"><dxf><font><color theme="0"/></font>
<fill><patternFill patternType="solid">
<fgColor rgb="FF00FF00"/><bgColor rgb="FF123456"/></patternFill></fill>
<border><left style="thin"><color theme="6"/></left></border></dxf></x14:dxfs></ext>
<ext xmlns:x14="http://schemas.microsoft.com/office/spreadsheetml/2009/9/main">
<x14:slicerStyles><x14:slicerStyle name="Mine"><x14:slicerStyleElements>
<x14:slicerStyleElement type="selectedItemWithData" dxfId="0"/>
<x14:slicerStyleElement type="unselectedItemWithData" dxfId="99"/>
</x14:slicerStyleElements></x14:slicerStyle></x14:slicerStyles></ext></extLst></styleSheet>"""


def _custom_colors() -> dict[str, str]:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("xl/styles.xml", _STYLES)
    theme = ["#FFFFFF", "#000000", "#EEEEEE", "#111111", "#4472C4", "#ED7D31", "#A5A5A5"]
    with zipfile.ZipFile(buf) as z:
        styles = custom_slicer_styles(z, theme)
    assert list(styles) == ["Mine"]  # not the table style
    return styles["Mine"]


def test_a_slicer_style_of_the_workbook_is_read() -> None:
    assert _custom_colors() == {
        "on_text": "#FFFFFF",
        "on_fill": "#123456",
        "on_line": "#A5A5A5",
        "off_text": "#EEEEEE",
        "background": "#404040",
        "border": "#A5A5A5",
        "header_text": "#FFFFFF",
        "header_line": "#A5A5A5",
    }


def test_a_slicer_is_drawn_in_its_dark_style(qapp) -> None:
    obj = FloatingObject(kind="slicer")
    obj.slicer = SlicerInfo("Size", [("0.2", True), ("0.5", True)], colors=_custom_colors())
    rect = QRect(0, 0, 160, 120)
    image = QImage(170, 130, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    paint_slicer(painter, obj, rect)
    painter.end()
    button = slicer_button_rects(obj, rect)[0]
    assert image.pixelColor(button.right() - 4, button.center().y()) == QColor("#123456")
    assert image.pixelColor(80, 115) == QColor("#404040")


# ------------------------------------------------------------ first scroll


def test_zoom_and_resize_before_any_scroll_keep_the_active_cell_just_in_view(qapp) -> None:
    sheet = SheetDataModel()
    sheet.view_state.active_cell = "S42"
    sheet.view_state.zoom_scale = 85
    sheet.extra["zoom"] = 85
    grid = GridViewport(sheet)
    grid.resize(900, 400)
    grid._apply_sheet_view_state()
    grid.viewport().grab()
    assert grid.verticalScrollBar().value() > 0

    grid.set_zoom(1.0)
    grid.resize(1400, 700)
    grid.viewport().grab()
    geo = grid.geometry_mapper
    visible = grid.viewport().height() - grid.col_header_height
    # no further than the first whole row that brings row 42 into view (#904)
    top = grid.verticalScrollBar().value()
    needed = geo.row_pos(42) - visible
    assert needed <= top < needed + geo.row_size(0) and top == geo.row_pos(geo.find_row_at(top))

    grid.verticalScrollBar().setValue(100)  # the person scrolls: that position is theirs
    grid.resize(1400, 500)
    grid.viewport().grab()
    assert grid.verticalScrollBar().value() == 100
