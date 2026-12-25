# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""A horizontal 3-D bar chart is turned in perspective, as Excel 2010 draws it (#783, X-05)."""

from __future__ import annotations

import re
from typing import Any

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.presentation.chart.io import parse_chart_xml
from atboffice.modules.presentation.chart.painter import ChartPainter, _label_gap
from atboffice.modules.presentation.chart.renderers.three_d import (
    Projection,
    bar_share,
    uses_true_perspective,
)

GREEN = "9BBB59"


def _bar3d_xml(*, bar_dir: str = "bar", r_ang_ax: str | None = None, n: int = 12) -> bytes:
    """The NoExtDataB1.xlsx chart: one series, ``n`` rising values, perspective 30."""
    rang = f'<c:rAngAx val="{r_ang_ax}"/>' if r_ang_ax is not None else ""
    pts = "".join(f'<c:pt idx="{i}"><c:v>{i + 3}</c:v></c:pt>' for i in range(n))
    return (
        '<c:chartSpace xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart" '
        'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><c:chart>'
        f'<c:view3D><c:perspective val="30"/>{rang}</c:view3D><c:plotArea><c:layout/>'
        f'<c:bar3DChart><c:barDir val="{bar_dir}"/><c:grouping val="clustered"/>'
        '<c:ser><c:idx val="0"/><c:order val="0"/><c:spPr><a:solidFill>'
        f'<a:srgbClr val="{GREEN}"/></a:solidFill></c:spPr><c:val><c:numRef><c:numCache>'
        f'<c:ptCount val="{n}"/>{pts}</c:numCache></c:numRef></c:val></c:ser>'
        '<c:gapWidth val="75"/><c:shape val="box"/><c:axId val="1"/><c:axId val="2"/>'
        '<c:axId val="0"/></c:bar3DChart><c:catAx><c:axId val="1"/><c:axPos val="l"/>'
        '<c:crossAx val="2"/></c:catAx><c:valAx><c:axId val="2"/><c:axPos val="b"/>'
        '<c:majorGridlines/><c:crossAx val="1"/></c:valAx></c:plotArea>'
        '<c:legend><c:legendPos val="b"/></c:legend></c:chart></c:chartSpace>'
    ).encode()


def _render(chart: Any, w: int = 480, h: int = 360) -> QImage:
    img = QImage(w, h, QImage.Format.Format_ARGB32)
    img.fill(QColor("white"))
    painter = QPainter(img)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    ChartPainter.paint_chart(painter, chart, QRectF(0, 0, w, h))
    painter.end()
    return img


def _is_bar(c: QColor) -> bool:
    return c.green() > c.red() + 25 and c.green() > c.blue() + 40


def _top_edge(img: QImage) -> dict[int, int]:
    """For each column, the first row painted in the series colour."""
    edge: dict[int, int] = {}
    for x in range(img.width()):
        for y in range(img.height()):
            if _is_bar(img.pixelColor(x, y)):
                edge[x] = y
                break
    return edge


def test_only_horizontal_perspective_bars_are_turned(qapp: Any) -> None:
    assert uses_true_perspective(parse_chart_xml(_bar3d_xml(), worksheet_defaults=True))
    # Right-angle axes keep the oblique view, and columns keep #770's.
    assert not uses_true_perspective(parse_chart_xml(_bar3d_xml(r_ang_ax="1")))
    assert not uses_true_perspective(parse_chart_xml(_bar3d_xml(bar_dir="col")))


def test_projection_turns_the_value_axis_toward_the_eye(qapp: Any) -> None:
    proj = Projection((300.0, 200.0, 10.0), {"rotX": 15, "rotY": 20, "perspective": 30})
    rect = QRectF(10, 20, 400, 300)
    proj.fit(rect)
    floor = [proj.at((x, 200.0, 0.0)) for x in (0.0, 100.0, 200.0, 300.0)]
    gaps = [b.x() - a.x() for a, b in zip(floor, floor[1:], strict=False)]
    # The right end is nearer: it sits lower and each step along it looks longer.
    assert floor[-1].y() > floor[0].y()
    assert gaps[0] < gaps[1] < gaps[2]
    near = proj.at((300.0, 0.0, 0.0)).y() - proj.at((300.0, 200.0, 0.0)).y()
    far = proj.at((0.0, 0.0, 0.0)).y() - proj.at((0.0, 200.0, 0.0)).y()
    assert abs(near) > abs(far)
    corners = proj.box_corners((0, 0, 0), (300.0, 200.0, 10.0))
    for p in (proj.at(c) for c in corners):
        assert rect.adjusted(-0.5, -0.5, 0.5, 0.5).contains(p)
    # The front of a bar faces the eye, its back never does.
    assert proj.faces_toward_eye((0.0, 0.0, -1.0), (150.0, 100.0, 0.0))
    assert not proj.faces_toward_eye((0.0, 0.0, 1.0), (150.0, 100.0, 10.0))
    assert proj.faces_toward_eye((0.0, -1.0, 0.0), (150.0, 0.0, 5.0))  # seen from above


def test_bars_recede_in_perspective_instead_of_lying_flat(qapp: Any) -> None:
    chart = parse_chart_xml(_bar3d_xml(), worksheet_defaults=True)
    edge = _top_edge(_render(chart))
    assert edge, "no bars were drawn"
    # The longest (top) bar slopes down toward its right end, as in Excel 2010 ...
    assert _right_drop(edge) > 8
    # ... where the oblique view of right-angle axes keeps it level.
    flat = parse_chart_xml(_bar3d_xml(r_ang_ax="1"), worksheet_defaults=True)
    assert abs(_right_drop(_top_edge(_render(flat)))) < 3


def _right_drop(edge: dict[int, int]) -> float:
    """How much lower the right fifth of the top edge sits than the left fifth."""
    xs = sorted(edge)
    left, right = xs[: len(xs) // 5], xs[-len(xs) // 5 :]
    return sum(edge[x] for x in right) / len(right) - sum(edge[x] for x in left) / len(left)


@pytest.mark.parametrize("kind", ["clustered", "stacked", "percentStacked"])
def test_every_grouping_draws_its_bars(qapp: Any, kind: str) -> None:
    xml = _bar3d_xml().replace(b'grouping val="clustered"', f'grouping val="{kind}"'.encode())
    chart = parse_chart_xml(xml, worksheet_defaults=True)
    assert uses_true_perspective(chart)
    assert len(_top_edge(_render(chart))) > 40


def _with_gap(gap: str) -> bytes:
    xml = _bar3d_xml()
    assert b"<c:gapWidth" in xml
    return re.sub(rb'<c:gapWidth val="[^"]*"/>', gap.encode(), xml)


@pytest.mark.parametrize(
    ("gap", "share"),
    [
        ('<c:gapWidth val="75"/>', 1 / 1.75),
        ('<c:gapWidth val="0"/>', 1.0),
        ('<c:gapWidth val="9000"/>', 1 / 6),
        ('<c:gapWidth val="wide"/>', 0.6),
        ("", 0.6),
    ],
)
def test_gap_width_sets_the_thickness_of_turned_bars(qapp: Any, gap: str, share: float) -> None:
    chart = parse_chart_xml(_with_gap(gap), worksheet_defaults=True)
    assert bar_share(chart.view3d, 1) == pytest.approx(share)


def test_a_wider_gap_draws_thinner_bars(qapp: Any) -> None:
    def ink(gap: int) -> int:
        xml = _with_gap(f'<c:gapWidth val="{gap}"/>')
        img = _render(parse_chart_xml(xml, worksheet_defaults=True))
        return sum(
            _is_bar(img.pixelColor(x, y)) for x in range(img.width()) for y in range(img.height())
        )

    assert ink(300) < 0.7 * ink(50)


def test_labels_stand_off_the_axes_only_where_there_is_room() -> None:
    assert _label_gap(100.0, 13.0) == 13.0
    assert _label_gap(8.0, 13.0) == 8.0
    assert _label_gap(-20.0, 13.0) == 4.0
