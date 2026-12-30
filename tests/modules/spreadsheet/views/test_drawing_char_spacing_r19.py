# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1289: letters of text boxes stand closer together or further apart where the file says so."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QRect
from PySide6.QtGui import QColor, QFontMetricsF, QImage, QPainter

from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_shape_text import shape_text_body_xml
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.floating_object import FloatingObject
from atboffice.modules.spreadsheet.models.shape_text import make_text_runs, retext, text_lines
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.modules.spreadsheet.views.object_layer import SpreadsheetObjectLayer
from atboffice.modules.spreadsheet.views.shape_text_painting import run_font

FIXTURE = (
    Path(__file__).parents[3]
    / "docs/excel/craft/libreoffice__46c75f0e0ad7__textbox-CondensedCharacterSpace.xlsx"
)
BASE = {"size": 20.0, "family": "Arial", "bold": False, "italic": False, "color": "#000000"}


def _box(*spacings: float | None) -> FloatingObject:
    """A text box with a run "word" for each of ``spacings``."""
    runs = [{**BASE, "text": "word", **({"spacing": s} if s else {})} for s in spacings]
    obj = FloatingObject(kind="textbox", text="word" * len(runs), font_size=20)
    obj.font_family = "Arial"
    obj.text_runs = make_text_runs(obj, [{"align": "left", "runs": runs}])
    return obj


def _ink_width(obj: FloatingObject) -> int:
    img = QImage(600, 160, QImage.Format.Format_RGB32)
    img.fill(QColor("white"))
    painter = QPainter(img)
    SpreadsheetObjectLayer._paint_object_text(painter, obj, QRect(0, 0, 600, 160))
    painter.end()
    inked = [
        x for x in range(600) if any(img.pixel(x, y) != 0xFFFFFFFF for y in range(img.height()))
    ]
    return inked[-1] - inked[0] + 1


def _spacings(obj: FloatingObject) -> list[float | None]:
    return [run.get("spacing") for line in text_lines(obj) or [] for run in line["runs"]]


def test_the_sample_is_as_narrow_as_in_excel(qapp) -> None:
    (box,) = read_xlsx(FIXTURE).sheets[0].drawings
    assert _spacings(box) == [-10.0]
    condensed = _ink_width(box)
    box.text_runs["lines"][0]["runs"][0].pop("spacing")
    # four gaps, each 10 pt = 13.3 sheet pixels smaller
    assert _ink_width(box) - condensed == pytest.approx(4 * 40 / 3, abs=2)


@pytest.mark.parametrize("points", [-3.0, 1.5, 6.0])
def test_the_width_follows_the_spacing(qapp, points: float) -> None:
    assert _ink_width(_box(points)) - _ink_width(_box(None)) == pytest.approx(4 * points, abs=2)


@pytest.mark.parametrize("dpi", [72, 96, 144])
def test_the_spacing_is_in_sheet_pixels_on_every_screen(qapp, dpi: int) -> None:
    run = {**BASE, "text": "word"}
    font, spaced = run_font(run, dpi), run_font({**run, "spacing": 3.0}, dpi)
    extra = [QFontMetricsF(f).horizontalAdvance("word") for f in (font, spaced)]
    assert extra[1] - extra[0] == pytest.approx(16.0, abs=0.5)


def test_text_without_spacing_keeps_its_plain_path() -> None:
    assert _box(None).text_runs is None
    assert _box(None, None).text_runs is None
    assert _spacings(_box(None, 2.0)) == [None, 2.0]


def test_zero_ends_a_spacing_the_paragraph_sets() -> None:
    import io
    import zipfile

    from atboffice.modules.spreadsheet.io.xlsx_drawing_shapes import DrawingContext, _run_style
    from atboffice.vfs import etree as ET

    a = "xmlns:a='http://schemas.openxmlformats.org/drawingml/2006/main'"
    with zipfile.ZipFile(io.BytesIO(), "w") as empty:
        ctx = DrawingContext(zip_file=empty, rels={}, theme={})
        base = {"family": "Arial", "spacing": 2.0}
        for attrs, want in (("", 2.0), ("spc='0'", None), ("spc='-150'", -1.5), ("spc='x'", None)):
            assert (
                _run_style(ET.fromstring(f"<a:rPr {a} {attrs}/>"), base, ctx).get("spacing") == want
            )


def test_spacing_survives_an_edit_and_a_save() -> None:
    (box,) = read_xlsx(FIXTURE).sheets[0].drawings
    retext(box, "Avail")
    assert _spacings(box) == [-10.0]
    assert 'spc="-1000"' in shape_text_body_xml(box)
    book = WorkbookModel()
    book.sheets[0].drawings.append(box)
    (again,) = read_xlsx(write_xlsx(book)).sheets[0].drawings
    assert again.text == "Avail" and _spacings(again) == [-10.0]
