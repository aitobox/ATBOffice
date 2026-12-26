# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1043: bullets stay beside long words, and custom date fields show their own text."""

from __future__ import annotations

import datetime

import pytest
from PySide6.QtGui import QImage

from atboffice.modules.presentation.models.placeholder_resolver import (
    evaluate_field_text,
)
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.text import (
    Paragraph,
    TextBody,
    TextRun,
)
from atboffice.modules.presentation.views.slide_renderer import (
    render_slide_high_fidelity,
)
from atboffice.modules.presentation.views.text_editor import (
    measure_text_body_height,
)
from tests.presentation.pptx_r9_helpers import NS, add_textbox, load, part, save


def _render(pres: Presentation) -> QImage:
    return render_slide_high_fidelity(pres.slides[0], pres, 960, 540)


def _ink_rows(image: QImage, x0: int, x1: int) -> list[tuple[int, int]]:
    """Runs of rows with dark pixels between columns ``x0`` and ``x1``."""
    dark = [
        any(image.pixelColor(x, y).value() < 128 for x in range(x0, x1))
        for y in range(image.height())
    ]
    runs: list[tuple[int, int]] = []
    for y, on in enumerate(dark):
        if on and (y == 0 or not dark[y - 1]):
            runs.append((y, y))
        elif on:
            runs[-1] = (runs[-1][0], y)
    return runs


def test_each_bullet_stands_beside_the_first_line_of_its_text(qapp) -> None:
    image = _render(load("font-scale"))
    bullets, lines = _ink_rows(image, 50, 72), _ink_rows(image, 80, 700)
    assert len(bullets) == 3
    assert len(lines) == 10  # PowerPoint: 3 + 4 + 3
    for bullet, first in zip(bullets, (lines[0], lines[3], lines[7]), strict=True):
        assert first[0] <= sum(bullet) / 2 <= first[1]


def _bulleted(text: str, bullet: bool = True) -> TextBody:
    props = {"marL": 27.0, "indent": -27.0}
    if bullet:
        props["bu"] = {"t": "char", "ch": "•"}
    return TextBody(paragraphs=[Paragraph(props=props, runs=[TextRun(text=text, size=20.0)])])


@pytest.mark.parametrize("text", ["A" * 120, "A" * 10, "word " * 30, "汉字" * 40])
def test_measured_height_has_no_line_for_the_bullet_alone(qapp, text: str) -> None:
    plain = TextBody(
        paragraphs=[Paragraph(props={"marL": 27.0}, runs=[TextRun(text=text, size=20.0)])]
    )
    height = measure_text_body_height(_bulleted(text), 300.0)
    assert height == pytest.approx(measure_text_body_height(plain, 300.0), abs=1.0)


def test_a_box_narrower_than_one_letter_still_lays_out(qapp) -> None:
    assert measure_text_body_height(_bulleted("WWWW"), 30.0) > 0


def test_a_custom_date_field_shows_the_text_in_the_file(qapp) -> None:
    pres = load("tdf126324")
    runs = [r for s in pres.slides[0].shapes if s.text for p in s.text.paragraphs for r in p.runs]
    (field,) = [r for r in runs if (r.field or "").startswith("datetime'")]
    assert evaluate_field_text(field, 0, pres) == "17"
    add_textbox(pres)
    saved = [f for f in part(save(pres)).iterfind(".//a:fld", NS) if "'" in f.get("type")]
    assert [f.find("a:t", NS).text for f in saved] == ["17"]
    assert saved[0].get("type") == field.field


@pytest.mark.parametrize(
    "kind", ["datetime", "datetime1", "datetime9", "datetime13", "datetimeFigureOut", "dt"]
)
def test_standard_date_fields_show_today(kind: str) -> None:
    today = datetime.date.today().strftime("%Y-%m-%d")
    assert evaluate_field_text(TextRun(text="old", field=kind)) == today


def test_slide_numbers_still_follow_the_slide() -> None:
    assert evaluate_field_text(TextRun(text="9", field="slidenum"), 2) == "3"
