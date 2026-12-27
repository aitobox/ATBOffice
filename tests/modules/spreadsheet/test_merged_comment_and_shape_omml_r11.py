# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Comment marks of merged cells, and equations in shapes (#1116)."""

from __future__ import annotations

import copy
import zipfile
from pathlib import Path

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QMouseEvent, QPainter

from atboffice.modules.spreadsheet.io.xlsx_drawing_shapes import DrawingContext, _parse_text
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.floating_object import FloatingObject
from atboffice.modules.spreadsheet.models.shape_text import make_text_runs, retext, text_lines
from atboffice.modules.spreadsheet.models.sheet_model import CellComment, SheetDataModel
from atboffice.modules.spreadsheet.views.grid_viewport import GridViewport
from atboffice.modules.spreadsheet.views.object_layer import SpreadsheetObjectLayer
from atboffice.modules.spreadsheet.views.shape_text_painting import natural_width, paint_text_lines
from atboffice.vfs import etree as ET
from atboffice.vfs.strict_ooxml import is_xml_part, to_strict

FIXTURE = (
    Path(__file__).parents[2] / "docs/excel/craft/poi__880073bc86bc__LIBRE_OFFICE-128382-0.xlsx"
)
NS = (
    'xmlns:xdr="http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing" '
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
    'xmlns:a14="http://schemas.microsoft.com/office/drawing/2010/main" '
    'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
    'xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"'
)
HALF = (
    "<m:oMath><m:f><m:num><m:r><m:t>1</m:t></m:r></m:num>"
    "<m:den><m:r><m:t>2</m:t></m:r></m:den></m:f></m:oMath>"
)


# -- comment marks ------------------------------------------------------------


def _grid(qtbot, sheet: SheetDataModel) -> GridViewport:
    grid = GridViewport(model=sheet)
    qtbot.addWidget(grid)
    grid.resize(1000, 700)
    grid.show()
    return grid


def _is_red(image: QImage, at: QPoint) -> bool:
    return image.pixelColor(at) == QColor(255, 0, 0)


def test_mark_is_in_the_corner_of_the_merged_cell(qtbot) -> None:
    sheet = read_xlsx(FIXTURE).sheets[0]
    assert list(sheet.comments) == [(24, 1)]
    grid = _grid(qtbot, sheet)
    image = grid.grab().toImage()
    first, last = (
        QRect(grid._area_rect((24, 1, 24, 1), 0, 0)),
        grid._area_rect((24, 4, 24, 4), 0, 0),
    )
    assert _is_red(image, QPoint(last.x() + last.width() - 2, last.y() + 1))
    assert not _is_red(image, QPoint(first.x() + first.width() - 2, first.y() + 1))


def _sheet_with_merge() -> SheetDataModel:
    sheet = SheetDataModel()
    sheet.add_merge(1, 1, 2, 4)
    sheet.comments[(1, 1)] = CellComment(text="note")
    sheet.comments[(5, 1)] = CellComment(text="plain")
    return sheet


def test_mark_of_a_cell_on_its_own_stays(qtbot) -> None:
    grid = _grid(qtbot, _sheet_with_merge())
    image = grid.grab().toImage()
    cell = grid._area_rect((5, 1, 5, 1), 0, 0)
    assert _is_red(image, QPoint(cell.x() + cell.width() - 2, cell.y() + 1))


def test_mark_shows_while_the_first_column_is_scrolled_away(qtbot) -> None:
    grid = _grid(qtbot, _sheet_with_merge())
    bar = grid.horizontalScrollBar()
    while grid.cell_rect(1, 2).x() >= grid.row_header_width and bar.value() < bar.maximum():
        bar.setValue(bar.value() + 1)
    assert grid.cell_rect(1, 1).right() < grid.row_header_width + 1
    image = grid.grab().toImage()
    cell = QRect(grid.cell_rect(1, 4))
    assert cell.width() > 0
    assert _is_red(image, QPoint(cell.x() + cell.width() - 2, cell.y() + 1))


def test_any_part_of_the_merged_cell_shows_the_note(qtbot) -> None:
    grid = _grid(qtbot, _sheet_with_merge())
    assert grid._comment_area(2, 3) == (1, 1, 2, 4)
    at = QPointF(grid._area_rect((2, 3, 2, 3), 0, 0).center())
    none = Qt.MouseButton.NoButton
    grid.mouseMoveEvent(
        QMouseEvent(QEvent.Type.MouseMove, at, at, none, none, Qt.KeyboardModifier.NoModifier)
    )
    assert grid.hover_comment_cell == (1, 1)
    grid.grab()


# -- equations ----------------------------------------------------------------


def _equation_shape(sheet: SheetDataModel) -> FloatingObject:
    return next(d for d in sheet.drawings if d.name == "TextBox 3")


def test_equation_of_the_file_is_read() -> None:
    obj = _equation_shape(read_xlsx(FIXTURE).sheets[0])
    assert obj.text.startswith("𝑒^𝑥=1+𝑥/(1!)+𝑥^2/(2!)")
    (line,) = text_lines(obj)
    (run,) = line["runs"]
    assert "oMathPara" in run["math"]
    assert run["size"] == 11.0
    assert run["family"] == "Cambria Math"


def test_equation_is_drawn_in_the_middle_of_its_shape(qtbot) -> None:
    sheet = read_xlsx(FIXTURE).sheets[0]
    layer = SpreadsheetObjectLayer(model=sheet)
    qtbot.addWidget(layer)
    layer.resize(1000, 700)
    image = QImage(1000, 700, QImage.Format.Format_ARGB32)
    image.fill(QColor("white"))
    layer.render(image)
    rect = layer.get_object_rect(_equation_shape(sheet))
    dark = [
        x
        for x in range(rect.left(), rect.right())
        if any(image.pixelColor(x, y).lightness() < 100 for y in range(rect.top(), rect.bottom()))
    ]
    assert dark[-1] - dark[0] > rect.width() / 2
    assert abs((dark[0] + dark[-1]) / 2 - rect.center().x()) < 12


def _parts(path: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(path) as package:
        return {name: package.read(name) for name in package.namelist()}


def test_editing_a_cell_keeps_drawing_and_comments(tmp_path: Path) -> None:
    book = read_xlsx(FIXTURE)
    book.sheets[0].set_cell_value(60, 10, "x")
    out = tmp_path / "out.xlsx"
    write_xlsx(book, out)
    before, after = _parts(FIXTURE), _parts(out)
    assert set(before) <= set(after)
    assert after["xl/drawings/drawing1.xml"] == before["xl/drawings/drawing1.xml"]
    assert after["xl/comments1.xml"] == before["xl/comments1.xml"]


def test_equation_survives_a_change_to_the_drawings(tmp_path: Path) -> None:
    book = read_xlsx(FIXTURE)
    other = next(d for d in book.sheets[0].drawings if d.name == "TextBox 4")
    other.fill_type, other.fill_color = "solid", "#FF0000"
    out = tmp_path / "out.xlsx"
    write_xlsx(book, out)
    xml = _parts(out)["xl/drawings/drawing1.xml"].decode()
    assert 'Requires="a14"' in xml and "oMathPara" in xml
    old = _equation_shape(read_xlsx(FIXTURE).sheets[0])
    new = _equation_shape(read_xlsx(out).sheets[0])
    assert new.text == old.text
    assert text_lines(new)[0]["runs"][0]["size"] == 11.0


def test_a_new_colour_reaches_the_equation(tmp_path: Path) -> None:
    book = read_xlsx(FIXTURE)
    obj = _equation_shape(book.sheets[0])
    obj.text_color = "#C00000"
    obj.font_size = 14
    assert text_lines(obj)[0]["runs"][0]["color"] == "#C00000"
    out = tmp_path / "out.xlsx"
    write_xlsx(book, out)
    run = text_lines(_equation_shape(read_xlsx(out).sheets[0]))[0]["runs"][0]
    assert (run["color"], run["size"], bool(run["math"])) == ("#C00000", 14.0, True)


def _text_shape(body: str) -> FloatingObject:
    sp = ET.fromstring(f"<xdr:sp {NS}><xdr:txBody><a:bodyPr/>{body}</xdr:txBody></xdr:sp>")
    style = _parse_text(sp, DrawingContext(None, {}, {}), "#000000")
    obj = FloatingObject(id=1, text=style.text, text_align=style.align)
    obj.text_runs = make_text_runs(obj, style.lines)
    return obj


def test_equation_among_words() -> None:
    obj = _text_shape(
        f"<a:p><a:r><a:t>Half is </a:t></a:r><a14:m>{HALF}</a14:m><a:r><a:t> here</a:t></a:r></a:p>"
    )
    assert obj.text == "Half is 1/2 here"
    assert [bool(r.get("math")) for r in text_lines(obj)[0]["runs"]] == [False, True, False]


def test_fallback_text_stands_for_an_unreadable_choice() -> None:
    obj = _text_shape(
        '<a:p><mc:AlternateContent><mc:Choice Requires="a14"><a14:m/></mc:Choice>'
        "<mc:Fallback><a:r><a:t>one half</a:t></a:r></mc:Fallback></mc:AlternateContent></a:p>"
    )
    assert obj.text == "one half"
    assert obj.text_runs is None


def test_readable_choice_wins_over_its_fallback() -> None:
    obj = _text_shape(
        f'<a:p><mc:AlternateContent><mc:Choice Requires="a14"><a14:m>{HALF}</a14:m></mc:Choice>'
        "<mc:Fallback><a:r><a:t>other</a:t></a:r></mc:Fallback></mc:AlternateContent></a:p>"
    )
    assert obj.text == "1/2"


def test_typing_beside_an_equation_keeps_it_and_typing_in_it_makes_it_text() -> None:
    obj = _text_shape(f"<a:p><a:r><a:t>Half is </a:t></a:r><a14:m>{HALF}</a14:m></a:p>")
    beside, inside = copy.deepcopy(obj), copy.deepcopy(obj)
    retext(beside, "One half is 1/2")
    assert text_lines(beside)[0]["runs"][-1]["math"] == text_lines(obj)[0]["runs"][-1]["math"]
    retext(inside, "Half is 1/32")
    assert "math" not in str(inside.text_runs).replace("Cambria Math", "")
    assert inside.text == "Half is 1/32"


@pytest.mark.parametrize("text", ["{} hello", "Formula: {}", "{}\nmore", "a {} b"])
def test_typing_right_at_an_equation_keeps_it(text: str) -> None:
    obj = _equation_shape(read_xlsx(FIXTURE).sheets[0])
    xml = text_lines(obj)[0]["runs"][0]["math"]
    retext(obj, text.format(obj.text))
    runs = [run for line in text_lines(obj) for run in line["runs"]]
    assert [run["math"] for run in runs if run.get("math")] == [xml]
    assert "equation" not in {key for run in runs for key in run}


def test_equal_equations_side_by_side_stay_two() -> None:
    obj = _text_shape(
        f"<a:p><a:r><a:t>x </a:t></a:r><a14:m>{HALF}</a14:m><a14:m>{HALF}</a14:m></a:p>"
    )
    retext(obj, "y 1/21/2")
    assert [bool(r.get("math")) for r in text_lines(obj)[0]["runs"]] == [False, True, True]


def test_new_look_of_an_equation_outlives_typing(tmp_path: Path) -> None:
    book = read_xlsx(FIXTURE)
    obj = _equation_shape(book.sheets[0])
    obj.text_color, obj.font_size = "#C00000", 20
    retext(obj, obj.text + "\nmore")
    out = tmp_path / "out.xlsx"
    write_xlsx(book, out)
    run = text_lines(_equation_shape(read_xlsx(out).sheets[0]))[0]["runs"][0]
    assert (run["color"], run["size"]) == ("#C00000", 20.0)


def test_equation_of_a_strict_workbook_takes_a_new_look(tmp_path: Path) -> None:
    strict = tmp_path / "strict.xlsx"
    with zipfile.ZipFile(strict, "w", zipfile.ZIP_DEFLATED) as package:
        for name, data in _parts(FIXTURE).items():
            package.writestr(name, to_strict(data) if is_xml_part(name) else data)
    book = read_xlsx(strict)
    obj = _equation_shape(book.sheets[0])
    obj.text_color, obj.font_size = "#C00000", 20
    out = tmp_path / "out.xlsx"
    write_xlsx(book, out)
    xml = _parts(out)["xl/drawings/drawing1.xml"]
    assert b"schemas.openxmlformats.org/drawingml" not in xml
    assert b"schemas.openxmlformats.org/officeDocument/2006/math" not in xml
    run = text_lines(_equation_shape(read_xlsx(out).sheets[0]))[0]["runs"][0]
    assert (run["color"], run["size"]) == ("#C00000", 20.0)


@pytest.mark.parametrize("width", [60.0, 400.0])
def test_words_and_equation_wrap_inside_the_box(qapp, width: float) -> None:
    obj = _text_shape(
        f"<a:p><a:r><a:t>Half of it is </a:t></a:r><a14:m>{HALF}</a14:m>"
        "<a:r><a:t> and no more than that</a:t></a:r></a:p>"
    )
    image = QImage(500, 300, QImage.Format.Format_ARGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    lines = text_lines(obj)
    font = QFont("Calibri", 11)
    dpi = image.logicalDpiY()
    flags = int(Qt.AlignmentFlag.AlignTop) | int(Qt.TextFlag.TextWordWrap)
    paint_text_lines(painter, lines, QRectF(10, 10, width, 280), font, flags=flags, dpi=dpi)
    painter.end()
    dark = [
        (x, y)
        for x in range(500)
        for y in range(300)
        if QColor(image.pixel(x, y)).lightness() < 120
    ]
    assert max(x for x, _y in dark) <= 10 + width + 3
    rows = max(y for _x, y in dark) - min(y for _x, y in dark)
    assert (rows > 50) == (width < 100)
    assert natural_width(lines, font, dpi) > 100
