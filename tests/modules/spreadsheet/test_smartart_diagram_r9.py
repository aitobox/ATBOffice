# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""SmartArt on a sheet is drawn from its own parts and kept by a save (#1055)."""

from __future__ import annotations

import re
import zipfile
from pathlib import Path

import pytest
from PySide6.QtCore import QRect
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.floating_object import FloatingObject
from atboffice.modules.spreadsheet.views.object_layer import SpreadsheetObjectLayer

FIXTURE = (
    Path(__file__).parents[2]
    / "docs/excel/craft/libreoffice__12275492e8fc__tdf83671_SmartArt_import.xlsx"
)
DRAWING = "xl/drawings/drawing1.xml"
RELS = "xl/drawings/_rels/drawing1.xml.rels"


def _parts(path: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(path) as z:
        return {name: z.read(name) for name in z.namelist()}


def _changed(tmp_path: Path, change) -> Path:
    parts = _parts(FIXTURE)
    change(parts)
    path = tmp_path / "in.xlsx"
    with zipfile.ZipFile(path, "w") as z:
        for name, data in parts.items():
            z.writestr(name, data)
    return path


def _diagram(path: Path = FIXTURE) -> FloatingObject:
    (obj,) = read_xlsx(path).sheets[0].drawings
    return obj


def _paint(qtbot, obj: FloatingObject) -> QImage:
    layer = SpreadsheetObjectLayer()
    qtbot.addWidget(layer)
    image = QImage(360, 252, QImage.Format.Format_ARGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    layer._paint_object(painter, obj, QRect(0, 0, 360, 252))
    painter.end()
    return image


def test_stored_drawing_becomes_shapes() -> None:
    obj = _diagram()
    assert obj.kind == "diagram" and obj.chart_data is None
    backdrop, back, middle, front = obj.children
    assert backdrop.group_frac == (0.0, 0.0, 1.0, 1.0)
    assert [s.text for s in (back, middle, front)] == ["back", "middle", "front"]
    assert {s.geometry for s in (back, middle, front)} == {"ellipse"}
    assert [s.z_index for s in obj.children] == [0, 1, 2, 3]
    # Each circle stands on the same line and inside the one before.
    for outer, inner in ((back, middle), (middle, front)):
        ox, oy, ow, oh = outer.group_frac
        ix, iy, iw, ih = inner.group_frac
        assert ox < ix and ix + iw < ox + ow and oy < iy
        assert iy + ih == pytest.approx(oy + oh, abs=1e-4)


def test_circles_are_painted_in_their_colours(qtbot) -> None:
    image = _paint(qtbot, _diagram())
    corner = image.pixelColor(5, 5)
    assert corner.name() == "#fff2cc"  # accent 4, 80% lighter
    left_of_middle = image.pixelColor(65, 126)
    assert left_of_middle.red() > 230 and left_of_middle.blue() < 60  # gold
    left_of_front = image.pixelColor(105, 170)
    assert left_of_front.green() > max(left_of_front.red(), left_of_front.blue()) + 80
    in_front = image.pixelColor(180, 235)
    assert in_front.blue() > in_front.red() + 60


def test_untouched_and_cell_edits_keep_every_part(tmp_path) -> None:
    book = read_xlsx(FIXTURE)
    book.sheets[0].set_cell_value(20, 0, "x")
    out = tmp_path / "out.xlsx"
    write_xlsx(book, out)
    before, after = _parts(FIXTURE), _parts(out)
    for name in before:
        if "diagrams/" in name or "drawings/" in name:
            assert after[name] == before[name], name


def test_moved_diagram_is_saved_as_smartart(tmp_path) -> None:
    book = read_xlsx(FIXTURE)
    sheet = book.sheets[0]
    sheet.drawings[0].from_point.row += 1
    sheet.drawings[0].to_point.row += 1
    sheet.drawings[0].name = "Moved"
    sheet.dirty = True
    out = tmp_path / "out.xlsx"
    write_xlsx(book, out)
    before, after = _parts(FIXTURE), _parts(out)
    assert {n for n in before if "diagrams/" in n} <= set(after)
    xml = after[DRAWING].decode()
    assert "dgm:relIds" in xml and 'name="Moved"' in xml and "<xdr:grpSp>" not in xml

    def targets(parts):
        rels = parts[RELS].decode()
        return {
            (re.search(r'Id="(\w+)"', r)[1], re.search(r'Target="([^"]+)"', r)[1])
            for r in re.findall(r"<Relationship .*?>", rels)
        }

    assert targets(after) == targets(before)
    again = _diagram(out)
    assert again.from_point.row == 3
    assert [s.text for s in again.children] == ["", "back", "middle", "front"]


def test_copy_of_a_diagram_is_saved_as_its_shapes(tmp_path) -> None:
    book = read_xlsx(FIXTURE)
    sheet = book.sheets[0]
    copy = sheet.drawings[0].clone()
    copy.id, copy.z_index = 99, 1
    sheet.drawings.append(copy)
    out = tmp_path / "out.xlsx"
    write_xlsx(book, out)
    first, second = read_xlsx(out).sheets[0].drawings
    assert (first.kind, second.kind) == ("diagram", "group")
    assert [s.text for s in second.children][1:] == ["back", "middle", "front"]


def test_without_a_stored_drawing_the_data_is_laid_out(tmp_path, qtbot) -> None:
    def change(parts) -> None:
        del parts["xl/diagrams/drawing1.xml"]
        rels = parts[RELS].decode()
        parts[RELS] = re.sub(r'<Relationship Id="rId5".*?/>', "", rels).encode()

    obj = _diagram(_changed(tmp_path, change))
    assert obj.kind == "diagram"
    assert [s.text for s in obj.children if s.text] == ["back", "middle", "front"]
    assert not _paint(qtbot, obj).isNull()


def test_unknown_frame_is_no_chart_and_is_kept(tmp_path, qtbot) -> None:
    def change(parts) -> None:
        xml = parts[DRAWING].decode()
        xml = re.sub(
            r"<a:graphicData.*</a:graphicData>",
            '<a:graphicData uri="urn:other"><o:thing xmlns:o="urn:other"/></a:graphicData>',
            xml,
        )
        parts[DRAWING] = xml.encode()

    path = _changed(tmp_path, change)
    book = read_xlsx(path)
    obj = book.sheets[0].drawings[0]
    assert obj.kind == "diagram" and not obj.children
    blank = QImage(360, 252, QImage.Format.Format_ARGB32)
    blank.fill(QColor("white"))
    assert _paint(qtbot, obj) == blank
    obj.from_point.row += 1
    out = tmp_path / "out.xlsx"
    write_xlsx(book, out)
    assert 'xmlns:o="urn:other"' in _parts(out)[DRAWING].decode()
