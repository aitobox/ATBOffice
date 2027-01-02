# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1375: the parts of a data label stand apart by the separator the file names."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest
from lxml import etree
from PySide6.QtCore import QRectF
from PySide6.QtGui import QImage, QPainter

from atboffice.modules.presentation.chart.io import chart_to_xml, parse_chart_xml
from atboffice.modules.presentation.chart.model import ChartData, SeriesData
from atboffice.modules.presentation.chart.painter import ChartPainter
from atboffice.modules.presentation.chart.renderers import pie_doughnut
from atboffice.modules.presentation.chart.renderers.common import label_text
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx

CRAFT = Path(__file__).parents[2] / "docs/excel/craft"
SEMICOLON = CRAFT / "libreoffice__51b801344bc6__cool14390_chart_external_ref.xlsx"
NEW_LINE = CRAFT / "poi__b18d5fdda56b__45540_classic_Header.xlsx"
C = "{http://schemas.openxmlformats.org/drawingml/2006/chart}"


def _read(path: Path, part: str = "xl/charts/chart1.xml") -> ChartData:
    with zipfile.ZipFile(path) as z:
        return parse_chart_xml(z.read(part), worksheet_defaults=True)


def _chart(whole: str | None = None, kind: str = "pie", **point) -> ChartData:
    lbl: dict = {"show": True, "kind": "category+value"}
    if whole is not None:
        lbl["sep"] = whole
    if point:
        lbl["pts"] = {"0": {"show": True, "kind": "category+value"} | point}
    return ChartData(
        kind=kind, cats=["A", "B"], series=[SeriesData(name="S", vals=[1.0, 2.0], lbl=lbl)]
    )


def _text(chart: ChartData, index: int = 0) -> str:
    series = chart.series[0]
    return label_text(chart, series, index, series.vals[index], kind="category+value")


def _drawn(chart: ChartData, monkeypatch) -> list[str]:
    texts: list[str] = []
    monkeypatch.setattr(
        pie_doughnut, "draw_label", lambda _p, _fmt, _at, text, *_color: texts.append(text)
    )
    image = QImage(640, 380, QImage.Format.Format_ARGB32)
    painter = QPainter(image)
    ChartPainter.paint_chart(painter, chart, QRectF(0, 0, 640, 380))
    painter.end()
    return texts


def test_semicolons_as_in_excel(qapp, monkeypatch) -> None:
    texts = [" ".join(t.split()) for t in _drawn(_read(SEMICOLON), monkeypatch)]
    assert "配置类; 36; 11%" in texts
    assert "咨询类; 226; 69%" in texts
    assert not any("," in t for t in texts)


def test_a_new_line_as_in_excel(qapp, monkeypatch) -> None:
    texts = _drawn(_read(NEW_LINE), monkeypatch)
    assert "Consulting\n16.4%" in texts
    assert all(t.split("\n")[-1].endswith("%") and "," not in t for t in texts)


def test_a_comma_unless_told_otherwise(qapp) -> None:
    assert _text(_chart()) == "A, 1"
    assert _text(_chart("")) == "A1"


def test_the_label_of_a_point_has_its_own_or_that_of_the_series(qapp) -> None:
    chart = _chart(" - ", sep=" / ")
    assert (_text(chart, 0), _text(chart, 1)) == ("A / 1", "B - 2")
    assert _text(_chart(" - ", b=True)) == "A - 1"


@pytest.mark.parametrize("line_end", ["\r\n", "\r", "\n"])
def test_any_line_end_is_one_new_line(qapp, line_end: str) -> None:
    assert _text(_chart(line_end)) == "A\n1"


@pytest.mark.parametrize("sep", ["; ", " ", "\n", "\r\n", " <&> ", ""])
@pytest.mark.parametrize("kind", ["pie", "col"])
def test_it_survives_writing(sep: str, kind: str) -> None:
    again = parse_chart_xml(chart_to_xml(_chart(sep, kind, sep=sep + "|")).encode())
    lbl = again.series[0].lbl
    assert lbl["sep"] == sep
    assert lbl["pts"]["0"]["sep"] == sep + "|"


def test_it_is_written_where_the_schema_has_it() -> None:
    chart = _chart("; ", dx=0.1)
    chart.series[0].lbl["leader"] = True
    root = etree.fromstring(chart_to_xml(chart).encode())
    whole = root.find(f".//{C}dLbls")
    assert [e.tag.removeprefix(C) for e in whole][-3:] == [
        "showBubbleSize",
        "separator",
        "showLeaderLines",
    ]
    assert whole.find(f"{C}dLbl")[-1].tag == f"{C}separator"
    assert "separator" not in chart_to_xml(_chart())


def test_it_outlives_the_dictionary_of_the_chart() -> None:
    chart = _chart("; ")
    assert ChartData.from_dict(chart.to_dict()).series[0].lbl["sep"] == "; "


def test_an_edited_chart_of_a_workbook_keeps_it(qapp, tmp_path) -> None:
    book = read_xlsx(SEMICOLON)
    sheet = next(s for s in book.sheets if any(d.kind == "chart" for d in s.drawings))
    drawing = next(d for d in sheet.drawings if d.kind == "chart")
    drawing.chart_data["title"] = "Edited"
    sheet.dirty = True
    out = tmp_path / "out.xlsx"
    write_xlsx(book, out)
    again = [d for s in read_xlsx(out).sheets for d in s.drawings if d.kind == "chart"]
    chart = ChartData.from_dict(again[0].chart_data)
    assert chart.title == "Edited"
    assert chart.series[0].lbl["sep"] == "; "


@pytest.mark.parametrize("path", [SEMICOLON, NEW_LINE])
def test_untouched_charts_are_saved_as_they_were(qapp, tmp_path, path: Path) -> None:
    out = tmp_path / "out.xlsx"
    write_xlsx(read_xlsx(path), out)
    with zipfile.ZipFile(path) as before, zipfile.ZipFile(out) as after:
        charts = [n for n in before.namelist() if n.startswith("xl/charts/chart")]
        assert charts
        for name in charts:
            assert after.read(name) == before.read(name)
