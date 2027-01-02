# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""A stored normAutofit is laid out the way PowerPoint does (#858)."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtGui import QFont, QImage, QTextCharFormat

from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.io.pptx_writer import write_pptx
from atboffice.modules.presentation.views.editor_blocks import bullet_start
from atboffice.modules.presentation.views.slide_canvas import SlideScene
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from atboffice.modules.presentation.views.text_editor import (
    ShapeTextEditorItem,
    _set_run_families,
)

FITTING = (
    Path(__file__).parents[2]
    / "docs/powerpoint/pptx/libreoffice__TextFittingComparisonWithMSO_3.pptx"
)
WIDTH = 1253  # the slide's width in the PowerPoint 2010 reference picture


@pytest.fixture
def deck(qapp):
    return read_pptx(FITTING)


def _fitted(pres):
    (shape,) = [s for s in pres.slides[0].shapes if s.text and s.text.font_scale < 1.0]
    return shape


def _ink(img: QImage, top: int, bottom: int, left: int = 74) -> tuple[int, int]:
    """First and last column with black ink between two rows, right of the bullets."""
    columns = [
        x
        for x in range(left, img.width())
        if any(max(img.pixelColor(x, y).getRgb()[:3]) < 110 for y in range(top, bottom))
    ]
    return columns[0], columns[-1]


def test_autofit_scale_and_reduction_survive_an_edit(deck) -> None:
    shape = _fitted(deck)
    assert (shape.text.font_scale, shape.text.ln_spc_reduction) == (0.925, 0.2)
    shape.x += 5
    deck.slides[0].is_dirty = True
    data = write_pptx(deck)
    again = _fitted(read_pptx(data))
    assert (again.text.font_scale, again.text.ln_spc_reduction) == (0.925, 0.2)
    xml = read_pptx(data).props["_source_package"].read_part("ppt/slides/slide1.xml")
    assert b'<a:normAutofit fontScale="92500" lnSpcReduction="20000"/>' in xml


def test_autofit_lines_end_where_powerpoint_ends_them(deck) -> None:
    img = render_slide_high_fidelity(deck.slides[0], deck, WIDTH, 705)
    full, fitted = _ink(img, 226, 270), _ink(img, 563, 603)
    # The text scales, its indent does not: both boxes start at the same column.
    assert abs(full[0] - fitted[0]) <= 1
    # PowerPoint 2010's line is 1041 px wide; one word more would end past 1200.
    assert abs((fitted[1] - fitted[0]) - 1041) <= 4


def test_autofit_indents_match_in_the_editor(deck) -> None:
    shape = _fitted(deck)
    scene = SlideScene(slide=deck.slides[0], presentation=deck)
    editor = ShapeTextEditorItem(scene.get_shape_item(shape.id))
    block = editor.document().firstBlock().blockFormat()
    assert (block.leftMargin(), bullet_start(block), block.textIndent()) == (18.0, 0.0, 0.0)
    editor._rescale_document(0.5)
    block = editor.document().firstBlock().blockFormat()
    assert (block.leftMargin(), bullet_start(block), block.textIndent()) == (18.0, 0.0, 0.0)


def test_autofit_text_is_measured_without_hinting(qapp) -> None:
    # Hinted advances are whole pixels on Windows: the line above then took a word more.
    fmt = QTextCharFormat()
    _set_run_families(fmt, "Arial")
    assert fmt.fontHintingPreference() == QFont.HintingPreference.PreferNoHinting
