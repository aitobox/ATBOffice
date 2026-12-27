# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Outlines of letters: gradients, compound lines, and behind the letters (#1135)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QPointF
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath

from atboffice.drawing.dml import DmlFill
from atboffice.drawing.text_painter import paint_text_path
from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.models.document import Document, Paragraph
from atboffice.modules.writer.models.text_effects import NS_W14, text_effects
from atboffice.modules.writer.views.canvas_view import WriterCanvasView

CRAFT = Path(__file__).parents[3] / "docs/word/craft"
FIXTURE = CRAFT / "libreoffice__af537bcd35be__TextEffects_TextOutline.docx"


def _lines(doc: Document) -> dict[str, dict[str, Any] | None]:
    paras = [b for b in doc.main.blocks if isinstance(b, Paragraph)]
    return {
        r.text: text_effects(r.r_pr.w14, doc.theme_colors).get("line")
        for p in paras
        for r in p.runs
        if getattr(r, "text", "")
    }


def _outline(body: str, attrs: str = 'w14:w="12700"') -> dict[str, Any] | None:
    xml = f'<w14:textOutline xmlns:w14="{NS_W14}" {attrs}>{body}</w14:textOutline>'
    return text_effects({"textOutline": xml}).get("line")


SOLID = '<w14:solidFill><w14:srgbClr w14:val="FF0000"/></w14:solidFill>'


def test_the_outlines_of_the_file() -> None:
    lines = _lines(read_docx(FIXTURE))
    gradient = lines["Gradient"]
    assert gradient is not None
    assert gradient["width"] == 4.0
    assert (gradient["cap"], gradient["cmpd"], gradient["dash"]) == ("rnd", "dbl", "dash")
    assert [round(s[0], 2) for s in gradient["fill"].stops] == [0.0, 0.3, 0.7, 1.0]
    assert gradient["fill"].angle == 60.0
    solid = lines["Solid"]
    assert solid == {
        "width": 0.75,
        "color": "#FF0000",
        "alpha": 1.0,
        "cap": "rnd",
        "join": "bevel",
    }
    assert lines["NoLine"] is None


def test_plain_outlines_are_read_as_before() -> None:
    plain = {"width": 1.0, "color": "#FF0000", "alpha": 1.0}
    assert _outline(SOLID) == plain
    assert _outline(f'{SOLID}<w14:prstDash w14:val="solid"/><w14:round/>') == plain
    assert _outline(f'{SOLID}<w14:miter w14:lim="800000"/>') == {**plain, "join": "miter"}
    assert _outline(f'{SOLID}<w14:miter w14:lim="0"/>') == plain
    assert _outline(SOLID, 'w14:w="0"') is None
    assert _outline("<w14:noFill/>") is None
    assert _outline("") is None


def _box() -> QPainterPath:
    path = QPainterPath()
    path.addRect(20, 20, 60, 20)
    return path


def _paint(effects: dict[str, Any]) -> QImage:
    image = QImage(100, 60, QImage.Format.Format_ARGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    paint_text_path(painter, _box(), effects, "#000000")
    painter.end()
    return image


def test_a_line_under_the_letters_leaves_them_whole(qapp: Any) -> None:
    line = {"width": 6.0, "color": "#FF0000", "alpha": 1.0}
    over, under = _paint({"line": line}), _paint({"line": {**line, "under": True}})
    assert over.pixelColor(50, 21) == QColor("red")
    assert under.pixelColor(50, 21) == QColor("black")
    assert over.pixelColor(50, 18) == under.pixelColor(50, 18) == QColor("red")


def test_letters_one_can_see_through_do_not_hide_their_outline(qapp: Any) -> None:
    line = {"width": 6.0, "color": "#FF0000", "alpha": 1.0, "under": True}
    glass = DmlFill(kind="solid", color="#0000FF", alpha=0.0)
    assert _paint({"line": line, "fill": glass}).pixelColor(50, 21) == QColor("red")


def test_a_double_gradient_line(qapp: Any) -> None:
    stops = [(0.0, "#0000FF", 1.0), (1.0, "#FFFF00", 1.0)]
    fill = DmlFill(kind="gradient", color="#0000FF", stops=stops, angle=0.0, grad_type="lin")
    line = {"width": 12.0, "color": "#0000FF", "alpha": 1.0, "fill": fill, "cmpd": "dbl"}
    image = _paint({"line": line})
    left, right = image.pixelColor(22, 15), image.pixelColor(78, 15)
    assert left.blue() > 180 > left.red()
    assert right.red() > 180 > right.blue()
    assert image.pixelColor(50, 20) == QColor("black")  # the gap between the two lines
    assert image.pixelColor(50, 19) == QColor("white")


def test_the_page_shows_coloured_rings_round_black_letters(qtbot: Any) -> None:
    view = WriterCanvasView(read_docx(FIXTURE))
    qtbot.addWidget(view)
    view.resize(1500, 1100)
    view.set_zoom(4.0)
    view.show()
    page, rect = view.pagination.pages[0], view.page_rect_canvas(0)
    corner = rect.topLeft() - QPointF(
        view.horizontalScrollBar().value(), view.verticalScrollBar().value()
    )
    image = view.viewport().grab().toImage()
    ratio = image.devicePixelRatio()
    column = page.regions[0].columns[0]

    def colours(index: int) -> list[QColor]:
        frag = column.fragments[index]
        left = corner.x() + view.pt_to_px(page.body_left + column.left - 3)
        top = corner.y() + view.pt_to_px(page.body_top + column.top + frag.top)
        return [
            image.pixelColor(int((left + x) * ratio), int((top + y) * ratio))
            for x in range(0, int(view.pt_to_px(90.0)), 2)
            for y in range(0, int(view.pt_to_px(26.0)), 2)
        ]

    gradient, solid, plain = (colours(i) for i in range(3))
    hues = {c.hue() // 30 for c in gradient if c.saturation() > 60}
    assert {1, 2} & hues and {6, 7} & hues  # from blue to yellow
    assert sum(c.lightness() < 20 for c in gradient) > 100
    red = sum(c.red() > 200 and c.green() < 60 for c in solid)
    black = sum(c.lightness() < 20 for c in solid)
    assert red > 20 and black > red
    assert all(c.saturation() < 10 or c.blue() > c.red() for c in plain)


@pytest.mark.parametrize("dash", ["solid", "dash"])
def test_compound_lines_can_be_dashed(qapp: Any, dash: str) -> None:
    line = {"width": 6.0, "color": "#FF0000", "alpha": 1.0, "cmpd": "dbl", "dash": dash}
    image = _paint({"line": line})
    outer = [image.pixelColor(x, 17) == QColor("red") for x in range(20, 80)]
    assert all(outer) == (dash == "solid") and any(outer)
