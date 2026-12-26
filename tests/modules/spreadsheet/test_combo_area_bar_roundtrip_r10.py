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


def test_empty_combination_can_be_drawn() -> None:
    _render(ChartData(kind="combo", cats=["a"], series=[]))
    _render(ChartData(kind="combo", series=[SeriesData(name="x", vals=[], secondary=True)]))
