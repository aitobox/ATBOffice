# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Layout widths come from the same Qt font metrics painting uses (#473)."""

from __future__ import annotations

import pytest
from PySide6.QtGui import QFont, QFontMetricsF, QImage

from atboffice.modules.writer.layout.portions import (
    is_cjk_char,
    measure_char_width,
    measure_text_width,
)
from atboffice.modules.writer.models.document import Document, Paragraph, reindex
from atboffice.modules.writer.views.canvas_view import WriterCanvasView

SIZE = 12.0


@pytest.fixture
def canvas(qtbot) -> WriterCanvasView:
    doc = Document()
    doc.main.blocks = [Paragraph()]
    reindex(doc)
    cv = WriterCanvasView(doc=doc)
    qtbot.addWidget(cv)
    return cv


def _paint_width_pt(cv: WriterCanvasView, family: str, text: str, bold: bool = False) -> float:
    _font, fm = cv._get_font_and_metrics(family, SIZE, bold=bold)
    return fm.horizontalAdvance(text) / cv.pt_to_px(1.0)


def _require_glyphs(cv: WriterCanvasView, family: str, text: str) -> None:
    font, _fm = cv._get_font_and_metrics(family, SIZE)
    fm = QFontMetricsF(font)
    # Other glyphs may come from Qt's fallback font, which layout measures too.
    if not fm.inFont("中"):
        pytest.skip(f"no installed font covers {family!r} for {text!r}")


@pytest.mark.parametrize(
    ("family", "text", "bold"),
    [
        ("Arial", "The quick brown fox jumps over the lazy dog 0123456789", False),
        ("Arial", "Wide MMMM and narrow iiii glyphs", True),
        ("Helvetica", "Helvetica layout matches the painted advance", False),
        ("Times New Roman", "Times New Roman layout matches the painted advance", False),
        ("Courier New", "Monospace columns line up", False),
    ],
)
def test_latin_layout_width_matches_paint(canvas, family: str, text: str, bold: bool) -> None:
    layout = measure_text_width(text, SIZE, family, bold=bold)
    painted = _paint_width_pt(canvas, family, text, bold=bold)
    # Unhinted em metrics vs hinted screen metrics: well under one glyph apart.
    assert layout == pytest.approx(painted, rel=0.02, abs=1.0)


@pytest.mark.parametrize(
    "text",
    ["中文排版测试，标点符号。", "中文Latin混排123 and more", "「引号」与（括号）"],
)
def test_cjk_and_mixed_layout_width_matches_paint(canvas, text: str) -> None:
    _require_glyphs(canvas, "SimSun", text)
    layout = measure_text_width(text, SIZE, "SimSun")
    painted = _paint_width_pt(canvas, "SimSun", text)
    assert layout == pytest.approx(painted, rel=0.03, abs=1.5)


def test_char_and_text_measurement_agree(canvas) -> None:
    text = "Mixed 中文 text，ｱｲｳ"
    total = sum(measure_char_width(ch, SIZE, "Arial") for ch in text)
    assert total == pytest.approx(measure_text_width(text, SIZE, "Arial"), abs=1e-6)


def test_halfwidth_forms_are_not_full_em(canvas) -> None:
    for ch in "ｱｲｳﾞ｡｢ￚ￨￮":
        assert not is_cjk_char(ch), hex(ord(ch))
    assert is_cjk_char("Ａ")  # fullwidth Latin stays a CJK-width glyph
    assert is_cjk_char("，")
    assert measure_char_width("中", SIZE, "Arial") == SIZE
    # Halfwidth glyphs take the real advance of whatever face paints them.
    text = "ｱｲｳ"
    assert measure_text_width(text, SIZE, "Arial") == pytest.approx(
        _paint_width_pt(canvas, "Arial", text), rel=0.03, abs=1.0
    )


def test_canvas_paint_font_matches_layout_unhinted_preference(canvas) -> None:
    """Canvas screen and print fonts disable hinting to match layout's unhinted metrics."""
    screen_font, _fm = canvas._get_font_and_metrics("Times New Roman", SIZE)
    assert screen_font.hintingPreference() == QFont.HintingPreference.PreferNoHinting

    img = QImage(32, 32, QImage.Format.Format_ARGB32)
    canvas._print_device = img
    canvas._print_font_metrics_cache = {}
    try:
        print_font, _pfm = canvas._get_font_and_metrics("Times New Roman", SIZE)
        assert print_font.hintingPreference() == QFont.HintingPreference.PreferNoHinting
    finally:
        canvas._print_device = None
        canvas._print_font_metrics_cache = None
