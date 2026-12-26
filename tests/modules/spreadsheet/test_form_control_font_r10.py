# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Captions of form controls are written in the font of the file (#1085)."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
from PySide6.QtCore import QRect
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.spreadsheet.io.xlsx_form_controls import _caption_style
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.floating_object import FloatingObject
from atboffice.modules.spreadsheet.models.sheet_model import CellData
from atboffice.modules.spreadsheet.views.object_painting import paint_form_control
from atboffice.vfs.opc import SourcePackage

FIXTURE = (
    Path(__file__).parents[2]
    / "docs/excel/craft/libreoffice__379e880d5eba__checkbox-form-control-font.xlsx"
)
RED = "#C9211E"


def _style(obj: FloatingObject) -> tuple[bool, bool, bool, bool]:
    return obj.text_bold, obj.text_italic, obj.text_underline, obj.text_strike


def test_captions_of_the_file() -> None:
    every, underlined = read_xlsx(FIXTURE).sheets[0].form_controls
    assert (every.text, every.text_color, _style(every)) == ("All effects", RED, (True,) * 4)
    assert (every.font_family, every.font_size) == ("DejaVu Sans", 8)
    assert (underlined.text, underlined.text_color) == ("Underlined", "#000000")
    assert _style(underlined) == (False, False, True, False)
    assert _style(FloatingObject.from_dict(every.to_dict())) == (True,) * 4


def _box(inner: str) -> str:
    return f"<v:textbox style='x'><div>{inner}</div></v:textbox>"


@pytest.mark.parametrize(
    ("inner", "expected"),
    [
        ("Plain", {}),
        ("", {}),
        (
            "<font face=Tahoma size=170 color=auto>x</font>",
            {"font_family": "Tahoma", "font_size": 8},
        ),
        ("<b> </b><STRIKE>x</STRIKE>", {"text_strike": True}),
        ("<b>x</b><i>y</i>", {"text_bold": True}),
        ("<br/><span>x</span>", {}),
        ("<font size='0' color='red'>x</font>", {}),
        ("<font face='A &amp; B'>x</font>", {"font_family": "A & B"}),
    ],
)
def test_caption_markup(inner: str, expected: dict) -> None:
    assert _caption_style(_box(inner)) == expected


def test_shape_without_a_caption_has_no_style() -> None:
    assert _caption_style("<x:ClientData/>") == {}


@pytest.mark.parametrize(
    "kind", ["formCheckbox", "formRadio", "formButton", "formLabel", "formGroup"]
)
def test_caption_is_painted_in_its_colour_and_font(qapp, kind: str) -> None:
    def pixels(**style: object) -> int:
        image = QImage(160, 40, QImage.Format.Format_ARGB32)
        image.fill(QColor("white"))
        painter = QPainter(image)
        obj = FloatingObject(kind=kind, text="Caption", text_color=RED, **style)
        paint_form_control(painter, obj, QRect(0, 0, 160, 40))
        painter.end()
        colours = (image.pixelColor(x, y) for x in range(160) for y in range(40))
        return sum(c.red() - c.green() > 100 for c in colours)

    plain = pixels()
    assert plain > 0
    for mark in ("text_bold", "text_underline", "text_strike"):
        assert pixels(**{mark: True}) > plain


def test_controls_survive_a_save() -> None:
    source = FIXTURE.read_bytes()
    wb = read_xlsx(source)
    wb.sheets[0].set_cell(9, 9, CellData(value="note"))
    raw = write_xlsx(wb, source_opc=SourcePackage.from_bytes(source))
    with zipfile.ZipFile(io.BytesIO(source)) as a, zipfile.ZipFile(io.BytesIO(raw)) as b:
        assert set(a.namelist()) <= set(b.namelist())
        for name in a.namelist():
            if "vml" in name or "ctrlProp" in name:
                assert a.read(name) == b.read(name)
