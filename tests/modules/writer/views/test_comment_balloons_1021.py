# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Balloons share the height of the page, a cut one says so; marks beside a header table (#1021)."""

from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.views import canvas_paint_objects
from atboffice.modules.writer.views.canvas_common import COLOR_MARKUP_AREA
from atboffice.modules.writer.views.canvas_view import WriterCanvasView
from atboffice.modules.writer.views.comment_balloons import fit_balloon_texts

CRAFT = Path(__file__).parents[3] / "docs" / "word" / "craft"
LONG = "openxml-sdk__7bff767f0b3d__Comment033.docx"
TABLES = "openxml-sdk__15ef959ac3e1__Comment035.docx"


def test_comments_that_fit_are_whole() -> None:
    assert fit_balloon_texts([10, 10], [30, 50], 10, 100, 0) == [30, 50]
    assert fit_balloon_texts([], [], 10, 100, 2) == []


def test_the_longest_comments_give_way_first_in_whole_lines() -> None:
    got = fit_balloon_texts([10, 10, 10], [10, 100, 60], 10, 132, 1)
    assert got == [10, 40, 40]  # 30 + 2 gaps + 90 of 132; five lines each would need 142


def test_every_comment_keeps_a_line_when_nothing_fits() -> None:
    assert fit_balloon_texts([10] * 5, [50, 0, 10, 80, 30], 10, 20, 2) == [10, 0, 10, 10, 10]


@pytest.fixture
def paint(qtbot: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    """Paint the comments of a document's first page; returns canvas, image, balloons, pills."""

    def _paint(name: str) -> tuple[WriterCanvasView, QImage, list[tuple[float, float]], int]:
        canvas = WriterCanvasView(read_docx(CRAFT / name))
        qtbot.addWidget(canvas)
        page = canvas.pagination.pages[0]
        rect = QRectF(0, 0, canvas.pt_to_px(page.width), canvas.pt_to_px(page.height))
        balloons: list[tuple[float, float]] = []
        pills: list[QRectF] = []
        stack, pill = canvas_paint_objects.stack_balloons, canvas_paint_objects.paint_overflow_pill

        def spy(anchors: Any, heights: Any, *rest: Any) -> list[float]:
            tops = stack(anchors, heights, *rest)
            balloons.extend(zip(tops, heights, strict=True))
            return tops

        def spy_pill(painter: Any, balloon: QRectF, *rest: Any) -> None:
            pills.append(balloon)
            pill(painter, balloon, *rest)

        monkeypatch.setattr(canvas_paint_objects, "stack_balloons", spy)
        monkeypatch.setattr(canvas_paint_objects, "paint_overflow_pill", spy_pill)
        image = QImage(
            int(rect.width() + canvas._comment_gutter_px()) + 4,
            int(rect.height()),
            QImage.Format.Format_RGB32,
        )
        image.fill(QColor("white"))
        painter = QPainter(image)
        canvas._paint_comments(painter, rect, page)
        painter.end()
        return canvas, image, balloons, len(pills)

    return _paint


def test_long_comments_all_fit_beside_their_page_and_say_that_they_are_cut(paint: Any) -> None:
    canvas, image, balloons, pills = paint(LONG)
    assert len(balloons) >= 10
    bottom = canvas.pt_to_px(canvas.pagination.pages[0].height)
    assert all(top >= 0 and top + height <= bottom + 0.5 for top, height in balloons)
    assert pills > 0
    # The strip beside the page is there as well.
    assert image.pixelColor(image.width() - 8, 5) == COLOR_MARKUP_AREA


def test_short_comments_have_no_overflow_mark(paint: Any) -> None:
    _canvas, _image, balloons, pills = paint(TABLES)
    assert balloons and pills == 0


def test_top_crop_marks_keep_clear_of_the_borders_of_a_header_table(qtbot: Any) -> None:
    canvas = WriterCanvasView(read_docx(CRAFT / TABLES))
    qtbot.addWidget(canvas)
    page = canvas.pagination.pages[0]
    rect = QRectF(0, 0, canvas.pt_to_px(page.width), canvas.pt_to_px(page.height))
    image = QImage(int(rect.width()), int(rect.height()), QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    canvas._paint_page_crop_marks(painter, rect, page)
    painter.end()
    table = next(f.table_layout for f in page.header.fragments if f.table_layout is not None)
    left = int(canvas.pt_to_px(page.body_left + table.x))
    right = int(canvas.pt_to_px(page.body_left + table.x + table.width))
    y = int(canvas.pt_to_px(page.section.mt))
    for row in range(y - 2, y + 3):
        assert all(image.pixelColor(x, row) == QColor("white") for x in range(left - 3, right + 4))


def test_floating_text_box_stands_at_its_anchor(qapp: Any) -> None:
    """231 pt down the page; LibreOffice puts it at 233 pt."""
    canvas = WriterCanvasView(read_docx(CRAFT / TABLES))
    (box, *_rest) = canvas.pagination.pages[0].float_boxes
    assert box.y == pytest.approx(231.0, abs=4.0)
