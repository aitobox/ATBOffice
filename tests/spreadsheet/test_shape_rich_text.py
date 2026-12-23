# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Shape text with runs of different formats is kept, drawn and saved (#878)."""

from __future__ import annotations

import io
import zipfile

import pytest
from PySide6.QtCore import QRect
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_shape_text import shape_text_body_xml
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.floating_object import FloatingObject
from atboffice.modules.spreadsheet.models.shape_text import retext, text_lines
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.modules.spreadsheet.views.object_layer import SpreadsheetObjectLayer


def _run(text: str, size: float, bold: bool = False, color: str = "#FF0000") -> dict:
    return {
        "text": text,
        "size": size,
        "family": "Arial",
        "bold": bold,
        "italic": False,
        "color": color,
    }


def _heading() -> FloatingObject:
    """The heading of 5c23413c29442.xlsx: 36 pt bold, 20 pt, 16 pt bold in one paragraph."""
    obj = FloatingObject(kind="textbox", text="Title-sub\nnext", font_size=16, text_bold=True)
    obj.font_family, obj.text_color, obj.fill_type = "Arial", "#FF0000", "none"
    obj.line_visible = False
    base = {"size": 16, "family": "Arial", "bold": True, "italic": False, "color": "#FF0000"}
    obj.text_runs = {
        "base": {**base, "align": "left"},
        "lines": [
            {
                "align": "left",
                "runs": [_run("Title", 36, True), _run("-", 20), _run("sub", 16, True)],
            },
            {"align": "center", "runs": [_run("next", 10.5, color="#0000FF")]},
        ],
    }
    return obj


def _reload(obj: FloatingObject) -> FloatingObject:
    wb = WorkbookModel()
    wb.sheets[0].drawings.append(obj)
    wb.sheets[0].dirty = True
    return read_xlsx(write_xlsx(wb)).sheets[0].drawings[0]


def _formats(obj: FloatingObject) -> list[list[tuple]]:
    return [
        [(r["text"], r["size"], r["bold"], r["color"]) for r in line["runs"]]
        for line in text_lines(obj) or []
    ]


def test_runs_survive_a_save() -> None:
    again = _reload(_heading())
    assert again.text == "Title-sub\nnext"
    assert _formats(again) == _formats(_heading())
    assert [line["align"] for line in text_lines(again) or []] == ["left", "center"]


def test_whole_text_format_survives_a_save() -> None:
    obj = FloatingObject(kind="textbox", text="a & b\nc", text_bold=True, text_italic=True)
    obj.text_align, obj.text_valign, obj.text_vert = "center", "bottom", "vert270"
    obj.text_insets = (1, 2, 3, 4)
    again = _reload(obj)
    assert again.text_runs is None
    for name in (
        *("text", "text_bold", "text_italic", "text_align", "text_valign"),
        *("text_vert", "text_insets"),
    ):
        assert getattr(again, name) == getattr(obj, name), name


def test_a_run_does_not_take_the_format_of_the_run_before() -> None:
    """``<a:rPr sz="2000">`` after a bold run is not bold, and a break starts a line."""
    body = shape_text_body_xml(_heading()).replace("</a:r><a:r>", "</a:r><a:br/><a:r>", 1)
    wb = WorkbookModel()
    wb.sheets[0].drawings.append(_heading())
    wb.sheets[0].dirty = True
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(write_xlsx(wb))) as src, zipfile.ZipFile(out, "w") as dst:
        for name in src.namelist():
            data = src.read(name)
            if name.startswith("xl/drawings/drawing"):
                text = data.decode()
                start, end = text.index("<xdr:txBody>"), text.index("</xdr:txBody>") + 13
                data = (text[:start] + body + text[end:]).encode()
            dst.writestr(name, data)
    obj = read_xlsx(out.getvalue()).sheets[0].drawings[0]
    assert obj.text == "Title\n-sub\nnext"
    assert _formats(obj)[1][0] == ("-", 20.0, False, "#FF0000")


def test_setting_a_whole_text_field_applies_to_every_run() -> None:
    obj = _heading()
    obj.text_color = "#00FF00"
    obj.text_align = "right"
    lines = text_lines(obj) or []
    assert {r["color"] for line in lines for r in line["runs"]} == {"#00FF00"}
    assert {line["align"] for line in lines} == {"right"}
    assert lines[0]["runs"][0]["size"] == 36


def test_dict_round_trip_and_clone() -> None:
    obj = FloatingObject.from_dict(_heading().to_dict())
    assert _formats(obj) == _formats(_heading())
    obj.text_runs["lines"][0]["runs"][0]["size"] = 1  # type: ignore[index]
    assert _formats(_heading())[0][0][1] == 36


@pytest.mark.parametrize(
    ("new_text", "first_line"),
    [
        ("Titles-sub\nnext", [("Titles", 36), ("-", 20), ("sub", 16)]),
        ("Title-sub", [("Title", 36), ("-", 20), ("sub", 16)]),
        ("Title-s\nub\nnext", [("Title", 36), ("-", 20), ("s", 16)]),
        ("A Title-sub\nnext", [("A Title", 36), ("-", 20), ("sub", 16)]),
        ("sub\nnext", [("sub", 16)]),
    ],
)
def test_editing_the_text_keeps_the_formats_around_the_edit(new_text, first_line) -> None:
    obj = _heading()
    retext(obj, new_text)
    assert obj.text == new_text
    assert [(t, s) for t, s, _b, _c in _formats(obj)[0]] == first_line


def test_replacing_all_text_drops_the_runs() -> None:
    obj = _heading()
    retext(obj, "")
    assert obj.text_runs is None
    obj = _heading()
    obj.text = "set elsewhere"  # a command that knows nothing of runs
    assert text_lines(obj) is None


def _ink(obj: FloatingObject) -> dict[str, QRect]:
    """Bounding box of each colour's pixels when ``obj``'s text is drawn."""
    image = QImage(500, 200, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    SpreadsheetObjectLayer._paint_object_text(painter, obj, QRect(0, 0, 500, 200))
    painter.end()
    boxes: dict[str, QRect] = {}
    for y in range(image.height()):
        for x in range(image.width()):
            c = image.pixelColor(x, y)
            name = "red" if c.red() > c.blue() + 120 else "blue" if c.blue() > c.red() + 120 else ""
            if name:
                boxes[name] = boxes.get(name, QRect(x, y, 1, 1)).united(QRect(x, y, 1, 1))
    return boxes


def test_runs_are_drawn_at_their_own_size_and_place(qapp) -> None:
    ink = _ink(_heading())
    plain = _heading()
    plain.text_runs = None
    assert ink["red"].height() > 1.5 * _ink(plain)["red"].height() / 2  # 36 pt over 16 pt
    assert ink["red"].height() >= 30
    assert ink["blue"].top() > ink["red"].bottom() - 12  # the second line is below
    assert abs(ink["blue"].center().x() - 250) < 15  # and centred


def test_drawing_rotated_text(qapp) -> None:
    obj = _heading()
    obj.text_vert = "vert"
    ink = _ink(obj)
    assert ink["red"].height() > ink["red"].width()
