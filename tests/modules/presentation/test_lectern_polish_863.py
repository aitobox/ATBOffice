# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Slide pane selection, inherited text margins and the cover page's face (#863)."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QRectF, QSize
from PySide6.QtGui import QColor, QFont, QFontDatabase, QFontInfo, QIcon, QImage, QPainter, QPixmap

from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.views.slide_canvas import SlideScene
from atboffice.modules.presentation.views.workspace import (
    LecternWorkspace,
    thumbnail_icon,
)
from atboffice.ui.styles.luna_2003 import current_ui_colors
from atboffice.utils.font_registry import font_design, slide_font_families

DECK = Path(__file__).parents[2] / "docs/powerpoint/pptx/libreoffice__master-slides.pptx"


def test_a_selected_thumbnail_icon_is_not_tinted(qapp) -> None:
    pixmap = QPixmap(40, 30)
    pixmap.fill(QColor("white"))
    for mode in (QIcon.Mode.Normal, QIcon.Mode.Selected, QIcon.Mode.Active):
        image = thumbnail_icon(pixmap).pixmap(QSize(40, 30), mode).toImage()
        assert image.pixelColor(20, 15) == QColor("white"), mode


def test_the_selected_slide_is_shown_opaque_in_an_accent_frame(qtbot) -> None:
    workspace = LecternWorkspace()
    qtbot.addWidget(workspace)
    workspace.load_presentation(Presentation.create_new(title="Deck"))
    workspace.resize(1000, 600)
    workspace.show()
    pane = workspace.thumbnail_list
    pane.item(0).setSelected(True)
    qtbot.wait(10)
    shot = pane.viewport().grab().toImage()
    rect = pane.visualItemRect(pane.item(0))
    row = [shot.pixelColor(x, rect.center().y()) for x in range(rect.left(), rect.right())]
    # The frame at the left edge has the accent; most of the row is the white slide itself.
    accent = QColor(current_ui_colors(pane).accent)
    assert any(
        max(abs(a - b) for a, b in zip(c.getRgb(), accent.getRgb())) < 40 for c in row[:12]
    ), [c.name() for c in row[:12]]
    assert sum(c == QColor("white") for c in row) > len(row) / 2


def test_text_margins_come_from_the_layout(qapp) -> None:
    pres = read_pptx(DECK)
    date, title, _subtitle = pres.slides[0].shapes
    assert date.text.insets == (0.0, 0.0, 0.0, 0.0)
    assert title.text.insets[0] == 0.0


def test_the_date_prompt_stays_inside_its_frame(qapp) -> None:
    pres = read_pptx(DECK)
    scene = SlideScene(slide=pres.slides[0], presentation=pres)
    scene.show_placeholder_prompts = True
    date = pres.slides[0].shapes[0]
    scale = 4
    image = QImage(int(date.w + 20) * scale, int(date.h + 20) * scale, QImage.Format.Format_RGB32)
    painter = QPainter(image)
    source = QRectF(date.x - 10, date.y - 10, int(date.w + 20), int(date.h + 20))
    scene.render(painter, QRectF(image.rect()), source)
    painter.end()

    def green(x: int, y: int) -> bool:
        color = image.pixelColor(x, y)
        return color.green() > 130 and color.green() > color.red() + 40

    rows = [y for y in range(image.height()) if any(green(x, y) for x in range(image.width()))]
    assert rows, "the prompt is not drawn"
    assert rows[0] > 10 * scale and rows[-1] < (10 + date.h) * scale


def test_the_cover_is_monospaced_where_poppins_is_missing(qapp) -> None:
    if any(f.startswith("Poppins") for f in QFontDatabase.families()):
        pytest.skip("Poppins is installed")
    title = read_pptx(DECK).slides[0].shapes[1]
    family = title.text.paragraphs[0].runs[0].font
    assert family.startswith("Poppins") and font_design(family) == "sans"
    font = QFont()
    font.setFamilies(slide_font_families(family))
    assert QFontInfo(font).fixedPitch()
