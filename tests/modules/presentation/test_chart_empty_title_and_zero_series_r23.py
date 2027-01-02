# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1409: a title written without text is not shown, and a chart without series is blank."""

from __future__ import annotations

import re
import zipfile
from pathlib import Path

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.core.i18n import safe_tr
from atboffice.modules.presentation.chart import painter as painter_module
from atboffice.modules.presentation.chart.io import parse_chart_xml
from atboffice.modules.presentation.chart.model import ChartData
from atboffice.modules.presentation.chart.painter import ChartPainter
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.writer.io.docx_graphics import read_chart

CORPUS = Path(__file__).parents[2] / "docs/excel/craft"
EMPTY_AXIS_TITLES = CORPUS / "poi__a85fa0e78248__64450.xlsx"
NO_SERIES = CORPUS / "poi__b7036160c542__56557.xlsx"
PART = "xl/charts/chart1.xml"


def _xml(path: Path) -> bytes:
    with zipfile.ZipFile(path) as z:
        return z.read(PART)


def _paint(chart: ChartData) -> QImage:
    image = QImage(600, 400, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    ChartPainter.paint_chart(painter, chart, QRectF(0, 0, 600, 400))
    painter.end()
    return image


def test_empty_axis_titles_are_not_shown() -> None:
    chart = parse_chart_xml(_xml(EMPTY_AXIS_TITLES), worksheet_defaults=True)
    assert len(chart.series) == 8
    assert "title" not in chart.ax.get("c", {}) and "title" not in chart.ax.get("v", {})


def test_axis_title_that_never_got_a_text_keeps_the_placeholder() -> None:
    # Without c:tx, Office shows the words "Axis Title" (#1122).
    xml = re.sub(rb"<c:tx><c:rich>.*?</c:rich></c:tx>(?=<c:overlay)", b"", _xml(EMPTY_AXIS_TITLES))
    chart = parse_chart_xml(xml, worksheet_defaults=True)
    assert chart.ax["c"]["title"] == chart.ax["v"]["title"] == safe_tr("坐标轴标题")


def test_written_axis_title_is_shown() -> None:
    xml = _xml(EMPTY_AXIS_TITLES).replace(b"<a:t></a:t>", b"<a:t>Uno</a:t>", 1)
    chart = parse_chart_xml(xml, worksheet_defaults=True)
    assert [chart.ax.get(k, {}).get("title") for k in "cv"] == ["Uno", None]


@pytest.mark.parametrize("options", [{"worksheet_defaults": True}, {"auto_title": True}])
def test_chart_without_series_has_no_title_and_no_entries(options: dict[str, bool]) -> None:
    chart = parse_chart_xml(_xml(NO_SERIES), **options)
    assert (chart.title, chart.cats, chart.series) == ("", [], [])


def test_chart_without_series_in_a_document_has_no_title() -> None:
    chart = read_chart(_xml(NO_SERIES).decode().split("?>", 1)[1])
    assert (chart.title, chart.cats) == ("", [])


def test_chart_without_series_is_painted_blank(monkeypatch: pytest.MonkeyPatch) -> None:
    entries: list[list[object]] = []
    draw = painter_module.draw_legend
    monkeypatch.setattr(
        painter_module,
        "draw_legend",
        lambda p, items, *a, **k: entries.append(items) or draw(p, items, *a, **k),
    )
    image = _paint(parse_chart_xml(_xml(NO_SERIES), worksheet_defaults=True))
    assert entries == [[]]
    inside = {image.pixelColor(x, y).name() for x in range(5, 595, 3) for y in range(5, 395)}
    assert inside == {"#ffffff"}


@pytest.mark.parametrize(
    "kind", ["col", "barStacked", "line", "areaPct", "scatter", "radar", "pie"]
)
def test_any_kind_without_series_and_categories_can_be_painted(kind: str) -> None:
    _paint(ChartData(kind=kind, cats=[], series=[]))


@pytest.mark.parametrize("path", [EMPTY_AXIS_TITLES, NO_SERIES])
def test_chart_part_is_saved_as_it_was(path: Path, tmp_path: Path) -> None:
    out = tmp_path / "out.xlsx"
    write_xlsx(read_xlsx(path), out)
    with zipfile.ZipFile(path) as before, zipfile.ZipFile(out) as after:
        assert set(before.namelist()) <= set(after.namelist())
        assert after.read(PART) == before.read(PART)
