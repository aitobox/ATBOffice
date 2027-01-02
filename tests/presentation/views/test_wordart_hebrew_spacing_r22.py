# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1395: the lines of "Square" WordArt keep the space between them, as in PowerPoint."""

from __future__ import annotations

import pytest

from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from tests.presentation.pptx_r9_helpers import add_textbox, fixture, load, names, save

DECK = "WordArtFontTheme"


def _bands(pres) -> list[tuple[int, int]]:
    """First and last row of each line of text, in points."""
    image = render_slide_high_fidelity(pres.slides[0], pres, round(pres.w), round(pres.h))
    bands: list[tuple[int, int]] = []
    for y in range(image.height()):
        if any(image.pixelColor(x, y).lightness() < 170 for x in range(0, image.width(), 1)):
            if bands and bands[-1][1] == y - 1:
                bands[-1] = (bands[-1][0], y)
            else:
                bands.append((y, y))
    return bands


def test_the_hebrew_lines_stand_apart_and_fill_the_shape(qapp) -> None:
    pres = load(DECK)
    (shape,) = pres.slides[0].shapes
    (top, upper_end), (lower_start, bottom) = _bands(pres)
    assert lower_start - upper_end > 0.1 * shape.h  # a fifth in PowerPoint; the fonts differ
    assert top == pytest.approx(shape.y, abs=2)
    assert bottom == pytest.approx(shape.y + shape.h, abs=2)


def test_a_single_line_still_fills_the_shape(qapp) -> None:
    pres = load(DECK)
    (shape,) = pres.slides[0].shapes
    del shape.text.paragraphs[1:]
    ((top, bottom),) = _bands(pres)
    assert (top, bottom) == (
        pytest.approx(shape.y, abs=2),
        pytest.approx(shape.y + shape.h, abs=2),
    )


def test_an_edit_elsewhere_keeps_all_parts(qapp) -> None:
    pres = load(DECK)
    add_textbox(pres)
    assert names(fixture(DECK)) <= names(save(pres))
