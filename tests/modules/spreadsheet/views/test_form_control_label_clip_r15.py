# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Captions of form controls stand on one line, in full height (#1195)."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QRect
from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter

from atboffice.modules.spreadsheet.io.xlsx_form_controls import _textbox_text
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.models.floating_object import FloatingObject
from atboffice.modules.spreadsheet.views.object_painting import paint_form_control

FIXTURE = (
    Path(__file__).parents[3]
    / "docs/excel/craft/libreoffice__c977f0909a6a__tdf111980_radioButtons.xlsx"
)
LEFT, TOP = 20, 40


def _ink_rows(kind: str, text: str, width: int, height: int) -> list[int]:
    """The pixel rows, from the top of the control, that hold ink of the caption."""
    image = QImage(400, 160, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    obj = FloatingObject(kind=kind, text=text, font_size=8, text_color="#FF0000")
    paint_form_control(painter, obj, QRect(LEFT, TOP, width, height))
    painter.end()

    def red(x: int, y: int) -> bool:
        c = QColor(image.pixel(x, y))
        return c.red() - max(c.green(), c.blue()) > 60

    return [y - TOP for y in range(160) if any(red(x, y) for x in range(400))]


def _line_height() -> int:
    font = QFont("Calibri")
    font.setPixelSize(max(8, round(8 * 4 / 3)))
    return QFontMetrics(font).height()


def test_captions_of_the_sample_are_single_lines() -> None:
    controls = read_xlsx(FIXTURE).sheets[0].form_controls
    captions = {c.text for c in controls if not c.text.startswith("ActiveX")}
    assert captions == {
        "Form button1",
        "Form button2",
        "Group Box 7",
        "Form groupbox1",
        "Form groupbox2",
        "Form outside groupbox3",
    }


@pytest.mark.parametrize(
    ("markup", "text"),
    [
        ("<div><font>Two\r\n   words</font></div>", "Two words"),
        ("<div>One<br>\r\n   Two</div>", "One\nTwo"),
        ("<div>One</div>\r\n   <div>Two</div>", "One\nTwo"),
        ("<div>a&nbsp;&nbsp;b &amp; c</div>", "a\u00a0\u00a0b & c"),
    ],
)
def test_only_breaks_in_the_text_break_a_caption(markup: str, text: str) -> None:
    assert _textbox_text(f"<v:textbox>{markup}</v:textbox>") == text


@pytest.mark.parametrize("kind", ["formRadio", "formCheckbox"])
@pytest.mark.parametrize("height", [8, 17, 22])
def test_a_low_control_shows_its_caption_whole(qapp, kind: str, height: int) -> None:
    """Too narrow for the caption, which then used to wrap and lose both lines."""
    whole = _ink_rows(kind, "Hgq Hgq", 200, 60)
    rows = _ink_rows(kind, "Hgq Hgq", 50, height)
    assert len(rows) == len(whole)


@pytest.mark.parametrize("kind", ["formRadio", "formCheckbox"])
def test_a_high_control_still_wraps(qapp, kind: str) -> None:
    rows = _ink_rows(kind, "Hgq Hgq", 50, 2 * _line_height() + 4)
    assert rows[-1] - rows[0] > _line_height()


def test_a_group_title_is_one_whole_line(qapp) -> None:
    rows = _ink_rows("formGroup", "Hgq\nHgq", 200, 60)
    assert rows == _ink_rows("formGroup", "Hgq Hgq", 200, 60)
    assert 0 <= rows[0] and rows[-1] <= _line_height()
