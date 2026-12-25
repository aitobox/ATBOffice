# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#954: distributed vertical text is not cut, and lines of a small badge do not collide."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.presentation.models.text import Paragraph, TextBody, TextRun
from atboffice.modules.presentation.views.text_editor import measure_text_body_height
from atboffice.modules.presentation.views.vertical_layout import render_vertical_text

ZOOM = 4
BOX = QRectF(20, 40, 40, 200)
FONTS = ["Noto Sans CJK SC", "SimSun", "Arial"]


def _ink_rows(text: str, algn: str, font: str, box: QRectF = BOX, size: float = 20.0) -> list[int]:
    """The pixel rows with ink, with ``text`` set in one ``eaVert`` column."""
    run = TextRun(text=text, size=size, font=font, font_ea=font, color="#000000")
    body = TextBody(vert="eaVert", paragraphs=[Paragraph(runs=[run], props={"algn": algn})])
    image = QImage(80 * ZOOM, 300 * ZOOM, QImage.Format.Format_Grayscale8)
    image.fill(QColor("white"))
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(ZOOM, ZOOM)
    render_vertical_text(painter, body, box, lambda _name: QColor("black"))
    painter.end()
    width = image.width()
    return [
        y
        for y in range(image.height())
        if any(value < 128 for value in bytes(image.constScanLine(y))[:width])
    ]


def _bands(rows: list[int]) -> list[tuple[int, int]]:
    """Runs of neighbouring rows: one per character, for characters without gaps."""
    bands = [[rows[0], rows[0]]]
    for y in rows[1:]:
        if y > bands[-1][1] + 1:
            bands.append([y, y])
        bands[-1][1] = y
    return [(top, bottom) for top, bottom in bands]


@pytest.mark.parametrize("font", FONTS)
def test_distributed_vertical_characters_are_whole(qapp, font: str) -> None:
    whole = _bands(_ink_rows("國", "l", font, QRectF(20, 40, 40, 100)))
    assert len(whole) == 1
    height = whole[0][1] - whole[0][0]
    bands = _bands(_ink_rows("國國國", "dist", font))
    assert len(bands) == 3
    assert [abs(bottom - top - height) <= 1 for top, bottom in bands] == [True] * 3
    # Strictly inside the box, and spread over all of it.
    assert bands[0][0] > BOX.top() * ZOOM
    assert bands[-1][1] < BOX.bottom() * ZOOM - 1
    assert bands[0][0] < (BOX.top() + 5) * ZOOM
    assert bands[-1][1] > (BOX.bottom() - 5) * ZOOM
    gaps = [b[0] - a[0] for a, b in zip(bands, bands[1:], strict=False)]
    assert abs(gaps[0] - gaps[1]) <= 1


@pytest.mark.parametrize("font", FONTS)
def test_full_distributed_column_keeps_its_last_character_whole(qapp, font: str) -> None:
    """Three 20 pt characters in 60 pt: no space to spread, but room above the first."""
    whole = _bands(_ink_rows("國", "l", font, QRectF(20, 40, 40, 100)))[0]
    bands = _bands(_ink_rows("國國國", "dist", font, QRectF(20, 40, 40, 60)))
    assert len(bands) == 3
    assert abs((bands[-1][1] - bands[-1][0]) - (whole[1] - whole[0])) <= 1
    assert bands[0][0] >= 40 * ZOOM
    assert bands[-1][1] < 100 * ZOOM - 1


def test_other_alignments_keep_their_place(qapp) -> None:
    top = _bands(_ink_rows("國國", "l", FONTS[0]))
    spread = _bands(_ink_rows("國國", "dist", FONTS[0]))
    assert abs(top[0][0] - spread[0][0]) <= 1
    assert top[1][0] - top[0][0] == pytest.approx(20 * ZOOM, abs=1)


# -- lines of a badge ---------------------------------------------------------------------


def _badge(*sizes: float, spacing: dict | None = None) -> TextBody:
    """``团圆佳节`` over ``LI YU ZHONG QIU``, whose runs have ``sizes``."""
    props = {"lnSpc": spacing} if spacing else {}
    words = ["LI ", "YU ZHONG QIU"]
    second = [TextRun(text=t, size=s) for t, s in zip(words, sizes, strict=True)]
    first = [TextRun(text="团圆佳节", size=8.0)]
    return TextBody(paragraphs=[Paragraph(runs=r, props=dict(props)) for r in (first, second)])


def test_line_is_as_high_as_its_largest_run(qapp) -> None:
    even = measure_text_body_height(_badge(8.0, 8.0), 400)
    assert measure_text_body_height(_badge(4.0, 8.0), 400) == pytest.approx(even, abs=0.1)
    assert measure_text_body_height(_badge(8.0, 4.0), 400) == pytest.approx(even, abs=0.1)


def test_reduced_badge_lines_keep_the_height_of_a_character(qapp) -> None:
    body = _badge(4.0, 8.0, spacing={"pct": 100.0})
    height = measure_text_body_height(body, 400, ln_spc_reduction=0.2)
    assert height == pytest.approx(2 * 8.0 * 1.2 * 0.8, abs=0.5)


def test_exact_spacing_and_wrapped_paragraphs_stay(qapp) -> None:
    exact = _badge(4.0, 8.0, spacing={"pts": 6.0})
    assert measure_text_body_height(exact, 400) == pytest.approx(12.0, abs=0.1)
    long = TextBody(
        paragraphs=[Paragraph(runs=[TextRun("a ", size=8.0), TextRun("word " * 20, size=16.0)])]
    )
    lines = measure_text_body_height(long, 200) / (8.0 * 1.2)
    assert lines == pytest.approx(round(lines), abs=0.05)
    assert lines > 1


def test_superscript_does_not_raise_a_line(qapp) -> None:
    runs = [TextRun("x", size=8.0), TextRun("2", size=12.0, baseline=30000)]
    body = TextBody(paragraphs=[Paragraph(runs=runs)])
    plain = TextBody(paragraphs=[Paragraph(runs=runs[:1])])
    assert measure_text_body_height(body, 400) == measure_text_body_height(plain, 400)
