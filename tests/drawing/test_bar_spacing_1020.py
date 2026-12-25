# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Flat bars keep the gap width and overlap of the file in every editor (#1020)."""

from pathlib import Path
from typing import Any

import pytest

from atboffice.modules.presentation.chart.io import chart_to_xml, parse_chart_xml
from atboffice.modules.presentation.chart.model import ChartData
from atboffice.modules.presentation.chart.renderers.bar_column import flat_bar_layout
from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.layout.pagination import paginate_document
from atboffice.modules.writer.models.drawing import ChartItem

STRICT = Path(__file__).parents[1] / "docs/word/docx/libreoffice__strict.docx"


def _chart(kind: str = "col", **spacing: float) -> ChartData:
    chart = ChartData.create_sample(kind)
    for name, value in spacing.items():
        setattr(chart, name, value)
    return chart


def test_a_chart_without_spacing_keeps_its_layout() -> None:
    share, width, step = flat_bar_layout(_chart(), 3)
    assert (share, width, step) == (0.6, pytest.approx(1 / 3), pytest.approx(1 / 3))


@pytest.mark.parametrize(
    ("gap", "overlap", "n", "share"),
    [
        (219, -27, 1, 1 / 3.19),  # one bar has no neighbour to overlap
        (150, 0, 3, 3 / 4.5),
        (100, 100, 3, 0.5),  # all bars on one spot
        (0, 0, 2, 1.0),
        (150, -50, 2, 2.5 / 4.0),
    ],
)
def test_bars_fill_the_band_as_office_does(
    gap: float, overlap: float, n: int, share: float
) -> None:
    got, width, step = flat_bar_layout(_chart(gap_width=gap, overlap=overlap), n)
    assert got == pytest.approx(share)
    assert (n - 1) * step + width == pytest.approx(1.0)  # the last bar ends the group
    assert got * width * gap / 100 == pytest.approx(1 - share)  # the gap is in bar widths


def test_a_stacked_chart_made_clustered_has_its_bars_side_by_side() -> None:
    xml = chart_to_xml(_chart("colStacked", gap_width=80.0))
    assert '<c:gapWidth val="80"/><c:overlap val="100"/>' in xml
    chart = parse_chart_xml(xml)
    assert (chart.gap_width, chart.overlap) == (80.0, None)
    chart.kind = "col"
    _share, width, step = flat_bar_layout(chart, 3)
    assert step == pytest.approx(width)


@pytest.mark.parametrize("kind", ["col", "bar", "combo"])
def test_spacing_survives_writing_and_the_dictionary(kind: str) -> None:
    chart = _chart(kind, gap_width=219.0, overlap=-27.0)
    if kind == "combo":
        chart.series[-1].secondary = True
    xml = chart_to_xml(chart)
    assert xml.index("<c:gapWidth") < xml.index("<c:overlap") < xml.index("<c:axId")
    for back in (parse_chart_xml(xml), ChartData.from_dict(chart.to_dict())):
        assert (back.gap_width, back.overlap) == (219.0, -27.0)


def test_unstated_or_broken_spacing_is_not_written() -> None:
    xml = chart_to_xml(_chart())
    assert "gapWidth" not in xml and "overlap" not in xml
    broken = xml.replace("<c:axId", '<c:gapWidth val="wide"/><c:overlap val="x"/><c:axId', 1)
    chart = parse_chart_xml(broken)
    assert (chart.gap_width, chart.overlap) == (None, None)


def test_strict_document_keeps_chart_caption_and_diagram_on_page_one(qapp: Any) -> None:
    doc = read_docx(STRICT)
    charts = [
        (p, run)
        for p in doc.main.blocks
        for run in getattr(p, "runs", [])
        if isinstance(run, ChartItem)
    ]
    ((caption, item),) = charts
    assert (item.width, item.height) == (pytest.approx(360.0), pytest.approx(216.0))
    assert (item.chart.gap_width, item.chart.overlap) == (219.0, -27.0)
    result = paginate_document(doc)
    assert result.find_para_pages(caption.id) == [0]
    diagram = next(
        p
        for p in doc.main.blocks
        if any(getattr(r, "children", None) for r in getattr(p, "runs", []))
    )
    assert result.find_para_pages(diagram.id) == [0]


def test_a_new_stacked_chart_tells_office_to_stack_its_bars() -> None:
    assert '<c:overlap val="100"/>' in chart_to_xml(_chart("barStacked"))


def test_spacing_from_a_dictionary_is_checked() -> None:
    chart = ChartData.from_dict({**_chart().to_dict(), "gapWidth": "150", "overlap": -900})
    assert (chart.gap_width, chart.overlap) == (150.0, -100.0)
    chart = ChartData.from_dict({**_chart().to_dict(), "gapWidth": -200})
    assert chart.gap_width == 0.0
    with pytest.raises(ValueError):
        ChartData.from_dict({**_chart().to_dict(), "gapWidth": "wide"})
