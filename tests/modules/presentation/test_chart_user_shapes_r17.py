# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1236: text boxes and arrows drawn on a chart (``c:userShapes``) are shown and kept."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.presentation.chart.io import chart_to_xml, parse_chart_xml
from atboffice.modules.presentation.chart.model import ChartData, SeriesData
from atboffice.modules.presentation.chart.painter import ChartPainter
from atboffice.modules.presentation.chart.user_shapes import paint_user_shapes
from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.io.pptx_writer import write_pptx
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.models.slide import Slide
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.writer.io.docx_graphics import read_chart

SAMPLE = (
    Path(__file__).parents[2]
    / "docs/excel/craft/openxml-sdk__c8a4a8300efd__DonutChart_TP10214150.xltx"
)
NS = (
    'xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart" '
    'xmlns:cdr="http://schemas.openxmlformats.org/drawingml/2006/chartDrawing" '
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
)
RED = '<a:solidFill><a:srgbClr val="FF0000"/></a:solidFill>'
BLUE_LINE = '<a:ln w="25400"><a:solidFill><a:srgbClr val="0000FF"/></a:solidFill></a:ln>'
BOUNDS = QRectF(0, 0, 400, 200)


def _xfrm(x: int, y: int, w: int, h: int, attrs: str = "") -> str:
    return f'<a:xfrm {attrs}><a:off x="{x}" y="{y}"/><a:ext cx="{w}" cy="{h}"/></a:xfrm>'


def _sp(look: str, xfrm: str = "", geom: str = "rect", text: str = "", tag: str = "sp") -> str:
    body = f"<cdr:txBody>{text}</cdr:txBody>" if text else ""
    return (
        f'<cdr:{tag}><cdr:spPr>{xfrm}<a:prstGeom prst="{geom}"/>{look}</cdr:spPr>{body}</cdr:{tag}>'
    )


def _anchor(content: str, start=(0.25, 0.25), end=(0.75, 0.75)) -> str:
    (x1, y1), (x2, y2) = start, end
    return (
        f"<cdr:relSizeAnchor><cdr:from><cdr:x>{x1}</cdr:x><cdr:y>{y1}</cdr:y></cdr:from>"
        f"<cdr:to><cdr:x>{x2}</cdr:x><cdr:y>{y2}</cdr:y></cdr:to>{content}</cdr:relSizeAnchor>"
    )


def _chart_with(*anchors: str) -> ChartData:
    part = f"<c:userShapes {NS}>{''.join(anchors)}</c:userShapes>".encode()
    plain = ChartData(cats=["a"], series=[SeriesData(name="s", vals=[1.0])])
    xml = chart_to_xml(plain, user_shapes_rid="rId7")
    return parse_chart_xml(xml, part_of={"rId7": part}.get)


def _paint(chart: ChartData) -> QImage:
    image = QImage(400, 200, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    # Through the dictionary, which is how the editors keep a chart
    data = json.loads(json.dumps(chart.to_dict()))
    paint_user_shapes(painter, ChartData.from_dict(data).user_shapes, BOUNDS)
    painter.end()
    return image


def _extent(image: QImage, wanted) -> tuple[int, int, int, int]:
    at = [
        (x, y)
        for y in range(image.height())
        for x in range(image.width())
        if wanted(image.pixelColor(x, y))
    ]
    xs, ys = [x for x, _ in at], [y for _, y in at]
    return min(xs), min(ys), max(xs), max(ys)


def _red(c: QColor) -> bool:
    return c.red() > 200 and c.green() < 60 and c.blue() < 60


def _blue(c: QColor) -> bool:
    return c.blue() > 200 and c.green() < 90 and c.red() < 90


def _sample_chart(path=SAMPLE) -> ChartData:
    sheet = read_xlsx(path).sheets[0]
    return ChartData.from_dict(next(d for d in sheet.drawings if d.kind == "chart").chart_data)


def test_a_shape_fills_its_anchor(qapp) -> None:
    left, top, right, bottom = _extent(_paint(_chart_with(_anchor(_sp(RED)))), _red)
    assert (left, top) == (100, 50)
    assert abs(right - 299) <= 1 and abs(bottom - 149) <= 1


def test_a_shape_of_a_fixed_size(qapp) -> None:
    anchor = (
        "<cdr:absSizeAnchor><cdr:from><cdr:x>0.5</cdr:x><cdr:y>0.5</cdr:y></cdr:from>"
        f'<cdr:ext cx="{12700 * 30}" cy="{12700 * 15}"/>{_sp(RED)}</cdr:absSizeAnchor>'
    )
    left, top, right, bottom = _extent(_paint(_chart_with(anchor)), _red)
    assert (left, top) == (200, 100)
    assert abs(right - 239) <= 1 and abs(bottom - 119) <= 1


def test_groups_in_groups_are_flattened(qapp) -> None:
    group = "<cdr:grpSp><cdr:grpSpPr><a:xfrm>{}</a:xfrm></cdr:grpSpPr>{}</cdr:grpSp>"
    space = (
        '<a:off x="{0}" y="0"/><a:ext cx="{1}" cy="100"/>'
        '<a:chOff x="0" y="0"/><a:chExt cx="100" cy="100"/>'
    )
    shape = _sp(RED, _xfrm(0, 0, 50, 100))
    nested = group.format(space.format(100, 100), shape)  # the right half of the outer one
    outer = group.format(space.format(0, 200).replace('chExt cx="100"', 'chExt cx="200"'), nested)
    left, _top, right, _bottom = _extent(_paint(_chart_with(_anchor(outer))), _red)
    assert left == 200 and abs(right - 249) <= 1


@pytest.mark.parametrize(("attrs", "tip_left"), [("", False), ('flipH="1"', True)])
def test_an_arrow_points_where_it_did(qapp, attrs, tip_left) -> None:
    line = BLUE_LINE.replace("</a:ln>", '<a:tailEnd type="triangle"/></a:ln>')
    arrow = _sp(line, _xfrm(0, 0, 9, 9, attrs), "straightConnector1", tag="cxnSp")
    image = _paint(_chart_with(_anchor(arrow, (0.25, 0.5), (0.75, 0.5))))
    ink = [
        sum(_blue(image.pixelColor(x, y)) for x in xs for y in range(200))
        for xs in (range(95, 115), range(285, 305))
    ]
    assert (ink[0] > ink[1]) == tip_left


def test_text_is_shown_in_its_colour(qapp) -> None:
    text = f'<a:bodyPr anchor="b"/><a:p><a:pPr algn="r"/><a:r><a:rPr sz="1200">{RED}</a:rPr>'
    image = _paint(_chart_with(_anchor(_sp("", text=f"{text}<a:t>Hello</a:t></a:r></a:p>"))))
    left, top, right, bottom = _extent(image, lambda c: c.red() - c.green() > 80)
    assert left > 220 and top > 110 and right <= 300 and bottom <= 150


def test_shapes_with_nothing_to_show_are_left_out() -> None:
    empty = _sp("", text="<a:bodyPr/><a:p><a:endParaRPr/></a:p>")
    assert _chart_with(_anchor(empty)).user_shapes["shapes"] == []


@pytest.mark.parametrize("part", [None, b"", b"<broken", b"\xff\xfe"])
def test_a_chart_without_its_shapes_part_still_opens(part) -> None:
    xml = chart_to_xml(ChartData.create_sample(), user_shapes_rid="rId1")
    chart = parse_chart_xml(xml, part_of=lambda _rid: part)
    assert chart.user_shapes is None and len(chart.series) == 3


def test_shapes_that_need_other_parts_are_not_written_without_them() -> None:
    picture = '<cdr:pic><cdr:blipFill><a:blip r:embed="rId1"/></cdr:blipFill></cdr:pic>'
    chart = _chart_with(_anchor(picture), _anchor(_sp(RED)))
    assert "embed" not in chart.user_shapes["xml"]
    assert "FF0000" in chart.user_shapes["xml"]


def test_the_callouts_of_the_sample(qapp) -> None:
    chart = _sample_chart()
    shapes = chart.user_shapes["shapes"]
    texts = [s["text"]["p"][0]["r"][0]["t"] for s in shapes if "text" in s]
    assert sorted(texts) == ["Worker 1", "Worker 2"]
    arrows = [s for s in shapes if s["geom"] == "straightConnector1"]
    assert len(arrows) == 2 and all(a["line"]["tail"]["type"] == "arrow" for a in arrows)

    # The arrows end on the inner and on the outer ring.
    bounds = QRectF(0, 0, 900, 560)
    x, y, w, h = chart.user_shapes["plot"]
    middle = ((x + w / 2) * 900, (y + h / 2) * 560)
    radius = min(w * 900, h * 560) / 2
    shares = []
    for arrow in arrows:
        (x1, y1), (x2, y2) = arrow["from"], arrow["to"]
        bx, by, _bw, bh = arrow["box"]
        tip = ((x1 + bx * (x2 - x1)) * 900, (y1 + (by + bh) * (y2 - y1)) * 560)
        far = ((tip[0] - middle[0]) ** 2 + (tip[1] - middle[1]) ** 2) ** 0.5
        shares.append(far / radius)
    assert 0.5 < min(shares) < 0.78 < max(shares) < 1.05

    image = QImage(900, 560, QImage.Format.Format_RGB32)
    painter = QPainter(image)
    ChartPainter.paint_chart(painter, chart, bounds)
    painter.end()
    ring = image.pixelColor(round(middle[0]), round(middle[1] - radius * 0.97))
    assert ring != image.pixelColor(round(middle[0]), round(middle[1]))


def test_an_untouched_workbook_keeps_the_parts(tmp_path) -> None:
    out = tmp_path / "out.xltx"
    write_xlsx(read_xlsx(SAMPLE), out)
    with zipfile.ZipFile(SAMPLE) as old, zipfile.ZipFile(out) as new:
        for name in ("xl/drawings/drawing2.xml", "xl/charts/_rels/chart1.xml.rels"):
            assert old.read(name) == new.read(name)


def test_an_edited_chart_of_a_workbook_keeps_its_shapes(tmp_path) -> None:
    book = read_xlsx(SAMPLE)
    chart = next(d for d in book.sheets[0].drawings if d.kind == "chart")
    chart.chart_data["title"] = "Hours"
    book.sheets[0].dirty = True
    out = tmp_path / "out.xlsx"
    write_xlsx(book, out)
    again = _sample_chart(out)
    assert again.title == "Hours"
    before = _sample_chart()
    assert again.user_shapes["shapes"] == before.user_shapes["shapes"]
    assert again.user_shapes["plot"] == pytest.approx(before.user_shapes["plot"])
    with zipfile.ZipFile(out) as z:
        assert b"drawingml.chartshapes+xml" in z.read("[Content_Types].xml")


def test_a_presentation_keeps_the_shapes(tmp_path) -> None:
    deck = Presentation(slides=[Slide(id="s1")])
    chart = _chart_with(_anchor(_sp(RED)))
    shape = Shape(id="c1", type="chart", x=50, y=50, w=400, h=300, chart=chart.to_dict())
    deck.slides[0].shapes.append(shape)
    out = tmp_path / "out.pptx"
    out.write_bytes(write_pptx(deck))
    read = next(s for s in read_pptx(out).slides[0].shapes if s.type == "chart").chart
    assert ChartData.from_dict(read).user_shapes["shapes"] == chart.user_shapes["shapes"]


def test_a_document_shows_the_shapes() -> None:
    xml = chart_to_xml(ChartData.create_sample(), user_shapes_rid="rId3")
    part = f"<c:userShapes {NS}>{_anchor(_sp(RED))}</c:userShapes>".encode()
    assert read_chart(xml, {"rId3": part}.get).user_shapes["shapes"]
    assert read_chart(xml).user_shapes is None
