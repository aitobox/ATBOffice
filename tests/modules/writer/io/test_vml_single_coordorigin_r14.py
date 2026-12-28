# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""VML pairs with one number left out, as in ``coordorigin="9201"`` (#1175)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QPointF

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_shapes import _parse_vml_pair
from atboffice.modules.writer.models.document import Document, Paragraph
from atboffice.modules.writer.models.drawing import ShapeItem
from atboffice.modules.writer.views.canvas_view import WriterCanvasView

SAMPLE = (
    Path(__file__).parents[3]
    / "docs/word/craft/libreoffice__13f668581306__vml-text-vertical-adjust.docx"
)


def _group(doc: Document) -> ShapeItem:
    paras = [b for b in doc.main.blocks if isinstance(b, Paragraph)]
    return next(r for p in paras for r in p.runs if isinstance(r, ShapeItem))


@pytest.mark.parametrize(
    ("raw", "pair"),
    [
        ("9201", (9201.0, 0.5)),
        ("9201,", (9201.0, 0.5)),
        (",100", (7.0, 100.0)),
        ("9211,-165", (9211.0, -165.0)),
        ("10, 20", (10.0, 20.0)),
        ("10 20", (10.0, 20.0)),
        ("36pt,1in", (36.0, 72.0)),
        ("36pt", (36.0, 0.5)),
        (",", (7.0, 0.5)),
        ("  ", (7.0, 0.5)),
        ("", (7.0, 0.5)),
        (None, (7.0, 0.5)),
        ("x,3", (7.0, 3.0)),
    ],
)
def test_the_number_left_out_is_the_default(raw: str | None, pair: tuple[float, float]) -> None:
    assert _parse_vml_pair(raw, (7.0, 0.5)) == pair


def test_text_box_is_inside_its_group() -> None:
    outer = _group(read_docx(SAMPLE))
    inner = outer.children[0].item
    box = inner.children[0]
    assert inner.width == pytest.approx(133.95, abs=0.01)
    assert box.x == pytest.approx(43.95, abs=0.01)
    assert box.x + box.item.width <= inner.width + 0.01


def test_vertical_text_is_painted_near_the_right_edge_of_the_page(qtbot: Any) -> None:
    view = WriterCanvasView(read_docx(SAMPLE))
    qtbot.addWidget(view)
    view.resize(900, 700)
    view.show()
    image = view.viewport().grab().toImage()
    ratio = image.devicePixelRatio()
    page = view.page_rect_canvas(0)
    origin = page.topLeft() - QPointF(
        view.horizontalScrollBar().value(), view.verticalScrollBar().value()
    )
    inked = []
    for x in range(int(page.width() * 0.75), int(page.width()) - 3):
        for y in range(3, 300):
            color = image.pixelColor(int((origin.x() + x) * ratio), int((origin.y() + y) * ratio))
            if color.name() == "#575f6d":
                inked.append((x, y))
    assert inked
    wide = max(p[0] for p in inked) - min(p[0] for p in inked)
    tall = max(p[1] for p in inked) - min(p[1] for p in inked)
    assert tall > 2 * wide  # "TEXT" runs down the page
