# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1235: captions of check boxes and option buttons are aligned as the file says."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest
from PySide6.QtCore import QRect
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.spreadsheet.io.xlsx_form_controls import _caption_place
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.floating_object import FloatingObject
from atboffice.modules.spreadsheet.views.object_painting import paint_form_control

CRAFT = Path(__file__).parents[3] / "docs/excel/craft"
SAMPLE = CRAFT / "libreoffice__979a88fc9dcf__checkbox-form-control-align.xlsx"
CENTERED = CRAFT / "libreoffice__379e880d5eba__checkbox-form-control-font.xlsx"
CONTROL = QRect(20, 20, 200, 80)


def _ink(text: str = "Text", rect: QRect = CONTROL, **look) -> QRect:
    """The bounds of the caption of a check box in ``rect``."""
    image = QImage(260, 140, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    obj = FloatingObject(kind="formCheckbox", text=text, text_color="#FF0000", **look)
    paint_form_control(painter, obj, rect)
    painter.end()
    at = [
        (x, y)
        for y in range(image.height())
        for x in range(image.width())
        if (c := image.pixelColor(x, y)).red() - max(c.green(), c.blue()) > 60
    ]
    xs, ys = [x for x, _ in at], [y for _, y in at]
    return QRect(min(xs), min(ys), max(xs) - min(xs) + 1, max(ys) - min(ys) + 1)


def test_the_sample_is_read() -> None:
    placed = {
        c.text: (c.text_align, c.text_valign) for c in read_xlsx(SAMPLE).sheets[0].form_controls
    }
    assert placed == {"All effects": ("right", "bottom"), "Underlined": ("center", "center")}


def test_captions_without_an_alignment_stay_where_they_were() -> None:
    controls = read_xlsx(CENTERED).sheets[0].form_controls
    assert {(c.text_align, c.text_valign) for c in controls} == {("left", "center")}


@pytest.mark.parametrize(
    ("body", "place"),
    [
        ("", ("left", "center")),
        ("<x:TextHAlign>Right</x:TextHAlign>", ("right", "center")),
        ("<x:TextVAlign>Top</x:TextVAlign>", ("left", "top")),
        ("<x:TextHAlign>Justify</x:TextHAlign>", ("left", "center")),
        (
            "<v:textbox><div style='text-align:center'>a</div></v:textbox>",
            ("center", "center"),
        ),
        (
            "<v:textbox><div style='text-align:left'>a</div></v:textbox>"
            "<x:TextHAlign>Right</x:TextHAlign><x:TextVAlign>Bottom</x:TextVAlign>",
            ("right", "bottom"),
        ),
    ],
)
def test_the_alignment_of_a_caption(body, place) -> None:
    assert _caption_place(body) == place


def test_captions_are_painted_where_they_belong(qapp) -> None:
    left = _ink(text_valign="center")
    right = _ink(text_align="right", text_valign="bottom")
    middle = _ink(text_align="center", text_valign="top")
    assert left.left() < 50
    assert abs(right.right() - CONTROL.right()) < 8
    assert abs(middle.center().x() - CONTROL.center().x()) <= 2
    assert middle.top() < left.top() < right.top()
    assert right.bottom() <= CONTROL.bottom()


def test_a_long_centred_caption_stays_clear_of_the_box(qapp) -> None:
    rect = QRect(20, 20, 90, 20)
    ink = _ink("Underlined 1", rect, text_align="center", text_valign="center", font_size=9)
    assert ink.left() >= rect.left() + 15


def test_the_sample_keeps_its_controls_when_saved(tmp_path) -> None:
    out = tmp_path / "out.xlsx"
    write_xlsx(read_xlsx(SAMPLE), out)
    with zipfile.ZipFile(SAMPLE) as old, zipfile.ZipFile(out) as new:
        assert set(old.namelist()) <= set(new.namelist())
        for name in old.namelist():
            if "ctrlProps" in name or name.endswith(".vml"):
                assert old.read(name) == new.read(name)
