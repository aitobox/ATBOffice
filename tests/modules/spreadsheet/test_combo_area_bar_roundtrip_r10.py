# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Charts that mix areas, columns and lines are drawn whole and survive a save (#1082)."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.presentation.chart.io import chart_to_xml, parse_chart_xml
from atboffice.modules.presentation.chart.model import ChartData, SeriesData
from atboffice.modules.presentation.chart.painter import ChartPainter
from atboffice.modules.presentation.chart.renderers.combo import combo_axes
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.sheet_model import CellData
from atboffice.modules.spreadsheet.tools.chart_builder import sync_range_charts
from atboffice.vfs.opc import SourcePackage

FIXTURE = Path(__file__).parents[2] / "docs/excel/craft/libreoffice__eb2852e5cd0b__tdf142851.xlsx"
CHART = "xl/charts/chart1.xml"
BLUE, ORANGE = "#4472c4", "#ed7d31"


@pytest.fixture(autouse=True)
def _app(qapp):
    return qapp


def _parts(raw: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        return {name: z.read(name) for name in z.namelist()}


def _chart_xml() -> str:
    return _parts(FIXTURE.read_bytes())[CHART].decode()


def _render(chart: ChartData) -> QImage:
    image = QImage(480, 300, QImage.Format.Format_ARGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    ChartPainter.paint_chart(painter, chart, QRectF(0, 0, 480, 300))
    painter.end()
    return image


def _count(image: QImage, colour: str) -> int:
    want = QColor(colour).rgb()
    return sum(
        image.pixel(x, y) == want for x in range(image.width()) for y in range(image.height())
    )


def _summary(chart: ChartData) -> list[tuple[str, bool, list[float]]]:
    return [(s.plot_kind(), s.secondary, s.vals) for s in chart.series]


# ---------------------------------------------------------------- the file


def _edited(source: bytes) -> tuple[object, bytes]:
    wb = read_xlsx(source)
    wb.sheets[0].set_cell(0, 25, CellData(value="note"))
    sync_range_charts(wb)  # what every edit in the window does
    return wb, write_xlsx(wb, source_opc=SourcePackage.from_bytes(source))


def test_editing_another_cell_keeps_the_chart_part() -> None:
    source = FIXTURE.read_bytes()
    before = _parts(source)
    _wb, raw = _edited(source)
    after = _parts(raw)
    assert after[CHART] == before[CHART]
    assert set(before) <= set(after)
    assert "xl/charts/chart2.xml" not in after
    rels = "xl/drawings/_rels/drawing1.xml.rels"
    assert after[rels] == before[rels]


def test_changed_numbers_reach_their_own_series() -> None:
    wb = read_xlsx(FIXTURE)
    wb.sheets[0].set_cell(1, 0, CellData(value=50))
    sync_range_charts(wb)
    data = ChartData.from_dict(wb.sheets[0].drawings[0].chart_data)
    assert _summary(data) == [("area", False, [10.0, 76.0]), ("col", False, [50.0, 32.0])]


def test_moved_chart_is_written_with_both_types() -> None:
    source = FIXTURE.read_bytes()
    wb = read_xlsx(source)
    wb.sheets[0].drawings[0].chart_data["title"] = "Mixed"
    raw = write_xlsx(wb, source_opc=SourcePackage.from_bytes(source))
    back = ChartData.from_dict(read_xlsx(raw).sheets[0].drawings[0].chart_data)
    assert back.title == "Mixed"
    assert _summary(back) == [("area", False, [10.0, 76.0]), ("col", False, [12.0, 32.0])]
    assert [s.color.lower() for s in back.series] == [ORANGE, BLUE]


@pytest.mark.parametrize("other", ["scatterChart", "stockChart"])
def test_unmodelled_second_type_never_changes_the_chart(other: str) -> None:
    """Of columns with a type the model cannot mix, the file's chart part is still kept."""
    parts = _parts(FIXTURE.read_bytes())
    xml = parts[CHART].decode().replace("areaChart>", "stockChart>")
    if other == "scatterChart":
        xml = xml.replace("stockChart>", "scatterChart>")
    parts[CHART] = xml.encode()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in parts.items():
            z.writestr(name, data)
    _wb, raw = _edited(buf.getvalue())
    assert _parts(raw)[CHART] == parts[CHART]


# ---------------------------------------------------------------- the picture


def test_columns_stand_in_front_of_the_area() -> None:
    chart = ChartData.from_dict(read_xlsx(FIXTURE).sheets[0].drawings[0].chart_data)
    image = _render(chart)
    assert _count(image, BLUE) > 2000
    assert _count(image, ORANGE) > 10000
    # In the second category the column covers the foot of the area.
    x = next(x for x in range(479, 0, -1) if image.pixel(x, 250) == QColor(BLUE).rgb())
    column = [QColor(image.pixel(x - 40, y)).name() for y in range(300)]
    assert column.index(ORANGE) < column.index(BLUE)
    assert ORANGE not in column[column.index(BLUE) + 2 : 255]


def _swapped() -> str:
    xml = _chart_xml()
    a, rest = xml.split("<c:areaChart>")
    area, rest = rest.split("</c:areaChart>")
    bar, rest = rest.split("</c:barChart>")
    return f"{a}{bar}</c:barChart><c:areaChart>{area}</c:areaChart>{rest}"


def test_file_order_of_the_types_does_not_matter() -> None:
    chart = parse_chart_xml(_swapped())
    assert [s.plot_kind() for s in chart.series] == ["col", "area"]
    assert _render(chart) == _render(parse_chart_xml(_chart_xml()))


def test_line_on_the_same_axes_shares_the_scale() -> None:
    xml = _swapped().replace("areaChart>", "lineChart>")
    chart = parse_chart_xml(xml)
    assert _summary(chart) == [("col", False, [12.0, 32.0]), ("line", False, [10.0, 76.0])]
    primary, secondary = combo_axes(chart, 200.0)
    assert secondary is None
    assert primary.ax["v"]["max"] == 80.0
    assert _summary(parse_chart_xml(chart_to_xml(chart))) == _summary(chart)


def test_multi_level_categories_do_not_disturb_the_types() -> None:
    levels = "".join(
        f'<c:lvl><c:pt idx="0"><c:v>{a}</c:v></c:pt><c:pt idx="1"><c:v>{b}</c:v></c:pt></c:lvl>'
        for a, b in (("a", "b"), ("x", "y"))
    )
    head, rest = _chart_xml().split("<c:cat>", 1)
    rest = rest.split("</c:cat>", 1)[1]
    cat = f"<c:cat><c:multiLvlStrRef><c:multiLvlStrCache>{levels}</c:multiLvlStrCache>"
    chart = parse_chart_xml(f"{head}{cat}</c:multiLvlStrRef></c:cat>{rest}")
    assert chart.cat_groups == [[(0, "x"), (1, "y")]]
    assert [s.plot_kind() for s in chart.series] == ["area", "col"]


def test_stacked_groups_and_secondary_columns_round_trip() -> None:
    chart = ChartData(
        kind="combo",
        cats=["a", "b"],
        series=[
            SeriesData(name="1", vals=[1.0, 2.0], plot="colStacked"),
            SeriesData(name="2", vals=[3.0, 4.0], plot="colStacked"),
            SeriesData(name="3", vals=[5.0, 60.0], plot="areaPct", secondary=True),
            SeriesData(name="4", vals=[7.0, 80.0], plot="col", secondary=True),
        ],
    )
    back = parse_chart_xml(chart_to_xml(chart))
    assert _summary(back) == _summary(chart)
    assert back.overlap == 100.0
    primary, secondary = combo_axes(back, 200.0)
    assert primary.ax["v"]["max"] >= 6.0  # the stack, not its tallest part
    assert secondary is not None and secondary.ax["v"]["max"] >= 100.0
    _render(back)


def _two(first: str, second: str, extra: str = "", cross: str = "between") -> str:
    """The file's chart as two other types, the second on axes of its own."""
    xml = (
        _chart_xml().replace("areaChart>", f"{first}>").replace("</c:val><c:extLst>", "</c:val>\0")
    )
    xml = "".join(p.split("</c:extLst>", 1)[-1] if i else p for i, p in enumerate(xml.split("\0")))
    head, bar = xml.split("<c:barChart>")
    bar, tail = bar.split("</c:barChart>")
    bar = bar.replace('<c:barDir val="col"/>', "").replace('<c:invertIfNegative val="0"/>', "")
    bar = bar.split("<c:gapWidth")[0] + '<c:axId val="3"/><c:axId val="4"/>'
    tail = tail.replace('crossBetween val="between"', f'crossBetween val="{cross}"')
    axes = '<c:valAx><c:axId val="4"/></c:valAx><c:catAx><c:axId val="3"/></c:catAx>'
    head = head.replace("<c:dLbls>", f"{extra}<c:dLbls>", 1)
    return f"{head}<c:{second}>{bar}</c:{second}>{tail}".replace(
        "</c:valAx>", f"</c:valAx>{axes}", 1
    )


def test_trend_error_bars_and_drop_lines_of_two_lines_are_kept(monkeypatch) -> None:
    trend = '<c:trendline><c:trendlineType val="linear"/></c:trendline>'
    errors = '<c:errBars><c:errValType val="fixedVal"/><c:val val="3"/></c:errBars>'
    xml = _two("lineChart", "lineChart").replace("<c:cat>", f"{trend}{errors}<c:cat>", 1)
    xml = xml.replace('<c:axId val="466007304"/>', '<c:dropLines/><c:axId val="466007304"/>', 1)
    chart = parse_chart_xml(xml)
    for back in (chart, parse_chart_xml(chart_to_xml(chart))):
        assert [(s.plot_kind(), s.secondary) for s in back.series] == [
            ("line", False),
            ("line", True),
        ]
        assert (back.series[0].trend, back.series[1].trend) == ("linear", "")
        assert back.series[0].err == {"type": "fixedVal", "val": 3.0}
        assert back.drop_lines
    assert chart_to_xml(chart).count("<c:dropLines/>") == 1
    with_them = _render(chart)
    chart.series[0].trend, chart.series[0].err, chart.drop_lines = "", None, False
    assert _render(chart) != with_them


def test_lines_without_markers_get_none() -> None:
    chart = parse_chart_xml(_two("lineChart", "lineChart"))
    assert [s.marker for s in chart.series] == [{"sym": "none"}] * 2


def test_points_on_the_edges_stay_there() -> None:
    chart = parse_chart_xml(_two("areaChart", "lineChart", cross="midCat"))
    assert 'crossBetween val="midCat"' in chart_to_xml(chart)
    chart.series[0].color = ORANGE
    inset = parse_chart_xml(_two("areaChart", "lineChart"))
    inset.series[0].color = ORANGE
    assert _count(_render(chart), ORANGE) > 1.5 * _count(_render(inset), ORANGE)


def test_combination_without_series_or_primary_ones_is_valid() -> None:
    assert "<c:barChart>" in chart_to_xml(ChartData(kind="combo", cats=["a"], series=[]))
    xml = chart_to_xml(
        ChartData(kind="combo", cats=["a"], series=[SeriesData(name="x", vals=[1], secondary=True)])
    )
    assert xml.count("<c:valAx>") == 1
    assert '<c:axId val="50010003"/>' not in xml


def test_new_data_and_templates_keep_the_types() -> None:
    from atboffice.modules.presentation.commands.visuals import _apply_data
    from atboffice.modules.spreadsheet.commands.chart_templates import _SERIES_LOOK

    chart = parse_chart_xml(_two("areaChart", "lineChart"))
    new = [{"name": "x", "values": [1, 2]}, {"name": "y", "values": [3, 4]}]
    _apply_data(chart, None, new, None)
    assert _summary(chart) == [("area", False, [1.0, 2.0]), ("line", True, [3.0, 4.0])]
    assert {"plot", "secondary"} <= set(_SERIES_LOOK)


def test_empty_combination_can_be_drawn() -> None:
    _render(ChartData(kind="combo", cats=["a"], series=[]))
    _render(ChartData(kind="combo", series=[SeriesData(name="x", vals=[], secondary=True)]))
