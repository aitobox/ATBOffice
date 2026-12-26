# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""VML "from center" page backgrounds repeat for the screen they were made for (#1093)."""

from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QImage, QPainter

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.models.document import Document
from atboffice.modules.writer.views.canvas_view import WriterCanvasView

CRAFT = Path(__file__).parents[3] / "docs/word/craft"
RADIAL = CRAFT / "openxml-sdk__fa9c9bc50add__background_-_yellow_2_green.docx"
LINEAR = CRAFT / "openxml-sdk__9bf2e1cea171__background_-_aqua_diagonal.docx"
TEXTURE = CRAFT / "openxml-sdk__011e2504d563__background_-_texture.docx"
YELLOW, GREEN = (255, 255, 0), (0, 176, 80)


class _Page:
    """The painted background, by points on the page."""

    def __init__(self, doc: Document) -> None:
        self.canvas = canvas = WriterCanvasView(doc)
        page = canvas.pagination.pages[0]
        self.rect = QRectF(0, 0, canvas.pt_to_px(page.width), canvas.pt_to_px(page.height))
        self.image = QImage(
            int(self.rect.width()), int(self.rect.height()), QImage.Format.Format_RGB32
        )
        painter = QPainter(self.image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        canvas._paint_page_background(painter, self.rect)
        painter.end()

    def at(self, x: float, y: float) -> tuple[int, ...]:
        px = self.canvas.pt_to_px(1.0)
        return self.image.pixelColor(int(x * px), int(y * px)).getRgb()[:3]


def test_the_background_of_the_file_repeats(qapp: Any) -> None:
    page = _Page(read_docx(RADIAL))
    # 800 by 600 pixels are 384 by 288 pt on the page, from its top left corner.
    for x, y in ((192, 144), (576, 144), (192, 432), (576, 432)):
        assert page.at(x, y) == pytest.approx(GREEN, abs=6)
    for x, y in ((1, 1), (384, 144), (192, 288), (384, 288), (100, 1), (1, 100)):
        assert page.at(x, y) == pytest.approx(YELLOW, abs=6)
    # Rectangles, not circles: the colour of the tile's edge reaches into its corners.
    assert page.at(192 - 96, 144) == pytest.approx(page.at(192 - 96, 144 - 70), abs=6)
    assert page.at(192, 144 - 72) == pytest.approx(page.at(192 - 90, 144 - 72), abs=6)


def test_the_focus_can_be_elsewhere(qapp: Any) -> None:
    doc = read_docx(RADIAL)
    doc.background.fill_to_rect = (0.0, 1.0, 1.0, 0.0)
    page = _Page(doc)
    assert page.at(1, 286) == pytest.approx(GREEN, abs=6)
    assert page.at(382, 144) == pytest.approx(YELLOW, abs=6)
    assert page.at(100, 1) == pytest.approx(YELLOW, abs=6)


def test_a_senseless_screen_size_is_not_tiled(qapp: Any) -> None:
    doc = read_docx(RADIAL)
    doc.background_screen_size = (1.0, 1.0)
    page = _Page(doc)
    assert page.at(306, 396) == pytest.approx(GREEN, abs=6)  # once, in the middle of the page


def test_other_backgrounds_do_not_use_the_tiles(qapp: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*_args: Any) -> bool:
        raise AssertionError("tiled")

    monkeypatch.setattr(WriterCanvasView, "_paint_screen_tiles_background", fail)
    for path in (LINEAR, TEXTURE):
        _Page(read_docx(path))


def test_the_background_is_saved_as_it_was(tmp_path: Path) -> None:
    out = tmp_path / "saved.docx"
    write_docx(read_docx(RADIAL), str(out))
    with zipfile.ZipFile(out) as z:
        xml = z.read("word/document.xml").decode("utf-8")
    assert 'targetscreensize="800,600"' in xml
    assert 'type="gradientRadial"' in xml and 'focusposition=".5,.5"' in xml
