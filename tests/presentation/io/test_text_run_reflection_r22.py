# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1393: the ``a:reflection`` of runs is kept, and as long as the one PowerPoint paints."""

from __future__ import annotations

import pytest

from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from tests.presentation.pptx_r9_helpers import NS, edited, load

DECK = "Text_withEffects_100chars_Animation__Fly_In__by_letter_"


def _reflections(slide) -> list[dict[str, str]]:
    return [dict(el.attrib) for el in slide.iterfind(".//a:r/a:rPr/a:effectLst/a:reflection", NS)]


def test_an_edit_keeps_the_reflection_of_every_run(qapp) -> None:
    before, after, _data = edited(DECK)
    assert len(_reflections(before)) == 2
    assert _reflections(after) == _reflections(before)


def _column(image, x: int, top: int, bottom: int) -> list[int]:
    return [image.pixelColor(x, y).red() for y in range(top, bottom)]


def test_the_reflection_fades_over_the_height_of_the_font(qapp) -> None:
    pres = load(DECK)
    body = pres.slides[0].shapes[1]
    # One run with a straight stem: "I" in 100 points has its foot on the baseline.
    paragraph = body.text.paragraphs[0]
    del body.text.paragraphs[1:], paragraph.runs[1:]
    (run,) = paragraph.runs
    run.text, run.size = "I", 100.0
    body.text.autofit = "none"
    image = render_slide_high_fidelity(pres.slides[0], pres, round(pres.w), round(pres.h))

    def ink(x: int) -> int:
        return sum(255 - v for v in _column(image, x, round(body.y), image.height()))

    # Right of the bullet, the column with the most ink runs down the middle of the stem.
    x = max(range(round(body.x) + 32, round(body.x) + 120), key=ink)
    column = _column(image, x, round(body.y), image.height())
    inked = [y for y, v in enumerate(column) if v < 250]
    steps = {y: column[y + 1] - column[y - 1] for y in inked[1:-1]}
    foot = max(steps, key=steps.__getitem__)  # where the letter ends and its picture begins
    # Half of the 95 points the font is high; the letter itself is 64 points high.
    assert inked[-1] - foot == pytest.approx(0.5 * 95.0, abs=4.0)
