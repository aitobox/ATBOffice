# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1288: text boxes show the underlines of their runs, in the colours the file gives them."""

from __future__ import annotations

import zipfile
from io import BytesIO
from pathlib import Path

import pytest
from PySide6.QtCore import QRect
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter

from atboffice.drawing.text_underline import paint_underline
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.floating_object import FloatingObject
from atboffice.modules.spreadsheet.models.shape_text import make_text_runs, retext, text_lines
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.modules.spreadsheet.views.object_layer import SpreadsheetObjectLayer

FIXTURE = (
    Path(__file__).parents[3] / "docs/excel/craft/libreoffice__0a08b31cb49a__underlineColor.xlsx"
)
RED = "#FF0000"


def _boxes() -> list[FloatingObject]:
    return read_xlsx(FIXTURE).sheets[0].drawings


def _paint(obj: FloatingObject, w: int = 200, h: int = 80) -> QImage:
    img = QImage(w, h, QImage.Format.Format_RGB32)
    img.fill(QColor("white"))
    painter = QPainter(img)
    SpreadsheetObjectLayer._paint_object_text(painter, obj, QRect(0, 0, w, h))
    painter.end()
    return img


def _rows(img: QImage, color: str, least: int) -> list[int]:
    """The rows of ``img`` with ``least`` pixels or more of ``color``."""
    want = QColor(color).rgb()
    return [
        y
        for y in range(img.height())
        if sum(img.pixel(x, y) == want for x in range(img.width())) >= least
    ]


def _bands(rows: list[int]) -> int:
    return sum(1 for y in rows if y - 1 not in rows)


def _runs(obj: FloatingObject) -> list[tuple]:
    return [
        (run["text"], run.get("underline"), run.get("underline_color"))
        for line in text_lines(obj) or []
        for run in line["runs"]
    ]


def _box(*runs: dict) -> FloatingObject:
    base = {"size": 20.0, "family": "Arial", "bold": False, "italic": False, "color": "#0000FF"}
    full = [{**base, **run} for run in runs]
    obj = FloatingObject(kind="textbox", text="".join(run["text"] for run in full), font_size=20)
    obj.font_family, obj.text_color = "Arial", "#0000FF"
    obj.text_runs = make_text_runs(obj, [{"align": "left", "runs": full}])
    return obj


def test_the_underlines_of_the_sample_are_read() -> None:
    top, bottom = _boxes()
    assert _runs(top) == [("Text Box", "dbl", RED)]
    # uFillTx is the colour of the text, which has no entry of its own
    assert _runs(bottom) == [
        ("Text", "heavy", None),
        (" ", "dbl", RED),
        ("Box", "dashLongHeavy", None),
    ]


def test_a_box_with_one_format_shows_its_double_underline(qapp) -> None:
    img = _paint(_boxes()[0])
    assert _bands(_rows(img, RED, 100)) == 2


def test_each_run_has_the_underline_of_its_own(qapp) -> None:
    box = _boxes()[1]
    purple = text_lines(box)[0]["runs"][2]["color"].upper()
    img = _paint(box)
    black, red = _rows(img, "#000000", 55), _rows(img, RED, 5)
    assert len(black) >= 3 and _bands(black) == 1  # one heavy line under "Text"
    assert _bands(red) == 2  # two lines, under the space only
    (y, *_rest) = black
    line = [QColor(img.pixel(x, y + 1)).name().upper() for x in range(img.width())]
    dashes = "".join("#" if name == purple else " " for name in line).split()
    assert len(dashes) >= 2 and max(map(len, dashes)) > 10
    assert line.index("#000000") < line.index(purple)


def test_text_without_an_underline_keeps_its_plain_path(qapp) -> None:
    plain = _box({"text": "Word"})
    assert plain.text_runs is None
    assert not _rows(_paint(plain), "#0000FF", 30)


def test_u_none_switches_an_underline_off() -> None:
    from atboffice.modules.spreadsheet.io.xlsx_drawing_shapes import DrawingContext, _run_style
    from atboffice.vfs import etree as ET

    a = "xmlns:a='http://schemas.openxmlformats.org/drawingml/2006/main'"
    with zipfile.ZipFile(BytesIO(), "w") as empty:
        ctx = DrawingContext(zip_file=empty, rels={}, theme={})
        base = {"family": "Arial", "underline": "sng", "underline_color": RED}
        assert _run_style(ET.fromstring(f"<a:rPr {a} u='none'/>"), base, ctx) == {"family": "Arial"}
        assert _run_style(ET.fromstring(f"<a:rPr {a}/>"), base, ctx) == base
        text = ET.fromstring(f"<a:rPr {a} u='heavy'><a:uFillTx/></a:rPr>")
        assert _run_style(text, base, ctx) == {"family": "Arial", "underline": "heavy"}
        line = "<a:uLn w='9525'><a:solidFill><a:srgbClr val='00FF00'/></a:solidFill></a:uLn>"
        own = _run_style(ET.fromstring(f"<a:rPr {a} u='sng'>{line}</a:rPr>"), base, ctx)
        assert own["underline_color"].upper() == "#00FF00"


def test_words_leaves_the_spaces_out(qapp) -> None:
    def longest(style: str) -> int:
        img = _paint(_box({"text": "iii   iii", "underline": style, "underline_color": RED}))
        (y, *_rest) = _rows(img, RED, 10)
        row = "".join("#" if img.pixel(x, y) == QColor(RED).rgb() else " " for x in range(200))
        return max(map(len, row.split()))

    assert longest("words") < longest("sng") / 2


@pytest.mark.parametrize("align", ["left", "center", "right"])
def test_a_wrapped_line_is_underlined_on_every_row(qapp, align: str) -> None:
    obj = _box({"text": "one two three four", "underline": "sng", "underline_color": RED})
    obj.text_runs["lines"][0]["align"] = align
    assert _bands(_rows(_paint(obj, w=90, h=160), RED, 20)) >= 2


@pytest.mark.parametrize(
    "style",
    ["sng", "words", "dbl", "heavy", "dotted", "dottedHeavy", "dash", "dashHeavy", "dashLong"]
    + ["dashLongHeavy", "dotDash", "dotDashHeavy", "dotDotDash", "dotDotDashHeavy"]
    + ["wavy", "wavyHeavy", "wavyDbl", "unknown"],
)
def test_every_style_is_painted_between_its_ends(qapp, style: str) -> None:
    img = QImage(100, 60, QImage.Format.Format_RGB32)
    img.fill(QColor("white"))
    painter = QPainter(img)
    fm = QFontMetricsF(QFont("Arial", 24))
    paint_underline(painter, style, 20.0, 80.0, 25.0, 32.0, fm, QColor(RED))
    painter.end()
    inked = {(x, y) for x in range(100) for y in range(60) if img.pixel(x, y) != 0xFFFFFFFF}
    assert len(inked) >= 20
    assert min(x for x, _y in inked) >= 19 and max(x for x, _y in inked) <= 80
    assert min(y for _x, y in inked) >= 24


def test_edited_text_keeps_its_underline_and_a_new_colour_leaves_the_lines_own(qapp) -> None:
    _top, box = _boxes()
    retext(box, "Texts Box")
    assert _runs(box)[0] == ("Texts", "heavy", None)
    box.text_color = "#00B050"
    assert [run[2] for run in _runs(box)] == [None, RED, None]
    img = _paint(box)
    assert _rows(img, "#00B050", 55)


def test_the_drawing_part_is_carried_when_nothing_changed() -> None:
    part = "xl/drawings/drawing1.xml"
    book = read_xlsx(FIXTURE)
    book.sheets[0].set_cell_value(0, 0, "x")
    with zipfile.ZipFile(FIXTURE) as old, zipfile.ZipFile(BytesIO(write_xlsx(book))) as new:
        assert old.read(part) == new.read(part)


def test_underlines_survive_when_the_drawing_is_written_anew() -> None:
    book = WorkbookModel()
    for box in _boxes():
        book.sheets[0].drawings.append(box)
    again = read_xlsx(write_xlsx(book)).sheets[0].drawings
    assert [_runs(box) for box in again] == [_runs(box) for box in _boxes()]
    copied = [FloatingObject.from_dict(box.to_dict()) for box in again]
    assert [_runs(box) for box in copied] == [_runs(box) for box in again]


def test_a_line_break_inside_a_run_still_breaks_the_line(qapp) -> None:
    obj = _box({"text": "ab\ncd", "underline": "sng", "underline_color": RED})
    rows = _rows(_paint(obj), RED, 15)
    assert _bands(rows) == 2 and rows[-1] - rows[0] > 15


def _red_columns(obj: FloatingObject) -> list[tuple[int, int]]:
    """The pieces of red underline, as their first and last pixel."""
    img = _paint(obj, w=300)
    (y, *_rest) = _rows(img, RED, 3)
    red = [x for x in range(img.width()) if img.pixel(x, y) == QColor(RED).rgb()]
    starts = [x for x in red if x - 1 not in red]
    return [(x, next(e for e in range(x, 300) if e + 1 not in red)) for x in starts]


def test_an_underline_follows_its_letters_through_mixed_directions(qapp) -> None:
    lined = {"underline": "sng", "underline_color": RED}
    word = _red_columns(_box({"text": "abc def", **lined}))
    ((x1, x2),) = word
    # The Latin words after Hebrew ones are underlined over their whole width.
    pieces = _red_columns(_box({"text": "\u05e9\u05dc\u05d5\u05dd"}, {"text": " abc def", **lined}))
    assert max(b - a for a, b in pieces) >= x2 - x1 - 1
    # A run of both directions, whose last letter stands beyond plain ones, is in two pieces.
    apart = _red_columns(_box({"text": "abc \u05e9", **lined}, {"text": "\u05dc\u05d5\u05dd def"}))
    assert len(apart) == 2
    spaced = {**lined, "text": "\u05e9\u05dc\u05d5\u05dd", "spacing": 4.0}
    assert len(_red_columns(_box(spaced))) == 1
