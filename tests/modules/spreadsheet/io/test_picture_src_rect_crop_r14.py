# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Pictures a file crops with ``a:srcRect`` are shown and saved cropped (#1186)."""

from __future__ import annotations

import re
import zipfile
from io import BytesIO

import pytest
from PySide6.QtCore import QBuffer, QIODevice, QRect
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.floating_object import AnchorType, FloatingObject
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.modules.spreadsheet.views.object_painting import paint_image
from tests.spreadsheet.ledger_command_helpers import Book

DRAWING = "xl/drawings/drawing1.xml"
# The four quarters of the picture, from the top left clockwise.
QUARTERS = ("#ff0000", "#00ff00", "#0000ff", "#ffff00")


def _png() -> bytes:
    image = QImage(400, 400, QImage.Format.Format_RGB32)
    painter = QPainter(image)
    for (x, y), color in zip(((0, 0), (200, 0), (200, 200), (0, 200)), QUARTERS, strict=True):
        painter.fillRect(QRect(x, y, 200, 200), QColor(color))
    painter.end()
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(buffer.data())


def _picture(**fields) -> FloatingObject:
    obj = FloatingObject(id=1, name="Logo", kind="image", image_data=_png(), **fields)
    obj.anchor_type, obj.abs_rect = AnchorType.ABSOLUTE, (0, 0, 100, 100)
    obj.line_visible = False
    return obj


def _file(src_rect: str) -> bytes:
    """A workbook whose picture has the ``src_rect`` markup in its ``blipFill``."""
    wb = WorkbookModel()
    wb.sheets[0].drawings.append(_picture())
    out = BytesIO()
    with (
        zipfile.ZipFile(BytesIO(write_xlsx(wb))) as source,
        zipfile.ZipFile(out, "w") as target,
    ):
        for name in source.namelist():
            data = source.read(name)
            if name == DRAWING:
                text, found = re.subn(r"(<a:blip [^>]*/>)", rf"\1{src_rect}", data.decode())
                assert found == 1
                data = text.encode()
            target.writestr(name, data)
    return out.getvalue()


def _blip_fill(data: bytes) -> str:
    with zipfile.ZipFile(BytesIO(data)) as package:
        name = next(n for n in package.namelist() if re.search(r"drawings/drawing\d+\.xml$", n))
        return re.search(r"<xdr:blipFill>.*?</xdr:blipFill>", package.read(name).decode()).group()


def _edited(source: bytes):
    """The workbook with its picture moved, so that the drawing part is written anew."""
    wb = read_xlsx(source)
    obj = wb.sheets[0].drawings[0]
    obj.abs_rect = (10, 10, 100, 100)
    obj.name = "Moved"
    obj.line_width += 1
    return wb, obj


def _painted(obj: FloatingObject) -> QImage:
    image = QImage(120, 120, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    paint_image(painter, obj, QRect(10, 10, 100, 100))
    painter.end()
    return image


def _colors(obj: FloatingObject) -> list[str]:
    """The colours near the corners of the frame, from the top left clockwise."""
    image = _painted(obj)
    return [image.pixelColor(*at).name() for at in ((15, 15), (104, 15), (104, 104), (15, 104))]


def test_a_crop_is_read_and_written_where_the_schema_has_it(qapp):
    rect = '<a:srcRect l="723" t="41954" r="1085" b="35204"/>'
    source = _file(rect)
    wb, obj = _edited(source)
    assert obj.image_adjust["crop"] == pytest.approx((0.00723, 0.41954, 0.01085, 0.35204))
    saved = write_xlsx(wb, None, source)
    assert re.findall(r"<a:(blip|srcRect|stretch)\b", _blip_fill(saved)) == [
        "blip",
        "srcRect",
        "stretch",
    ]
    assert rect in _blip_fill(saved)
    again = read_xlsx(saved).sheets[0].drawings[0]
    assert again.image_adjust == obj.image_adjust
    assert again.image_data == obj.image_data


@pytest.mark.parametrize(
    "rect",
    [
        "",
        "<a:srcRect/>",
        '<a:srcRect l="0" t="0"/>',
        '<a:srcRect l="60000" r="40000"/>',  # nothing would be left
        '<a:srcRect l="wide"/>',
    ],
)
def test_no_crop(qapp, rect):
    wb, obj = _edited(_file(rect))
    assert obj.image_adjust == {}
    assert "srcRect" not in _blip_fill(write_xlsx(wb, None, None))


def test_a_crop_in_percent(qapp):
    _wb, obj = _edited(_file('<a:srcRect l="10%" t="20.5%"/>'))
    assert obj.image_adjust["crop"] == pytest.approx((0.1, 0.205, 0.0, 0.0))


def test_only_the_part_that_is_left_is_painted(qapp):
    red, green, blue, yellow = QUARTERS
    assert _colors(_picture()) == [red, green, blue, yellow]
    right = _picture(image_adjust={"crop": (0.5, 0.0, 0.0, 0.0)})
    assert _colors(right) == [green, green, blue, blue]
    corner = _picture(image_adjust={"crop": (0.0, 0.5, 0.5, 0.0)})
    assert _colors(corner) == [yellow] * 4
    # Nothing is painted outside the frame.
    assert _painted(corner).pixelColor(5, 60).name() == "#ffffff"
    assert _painted(corner).pixelColor(60, 115).name() == "#ffffff"


def test_a_flipped_picture_is_cropped_before_it_is_turned(qapp):
    red, green, blue, yellow = QUARTERS
    obj = _picture(image_adjust={"crop": (0.0, 0.25, 0.5, 0.0)}, flip_h=True)
    assert _colors(obj) == [red, red, yellow, yellow]
    obj = _picture(image_adjust={"crop": (0.25, 0.0, 0.0, 0.5)}, flip_h=True, flip_v=True)
    assert _colors(obj) == [green, red, red, green]


def test_a_negative_crop_leaves_room(qapp):
    source = _file('<a:srcRect l="-100000"/>')
    wb, obj = _edited(source)
    assert _colors(obj) == ["#ffffff", QUARTERS[1], QUARTERS[2], "#ffffff"]
    assert '<a:srcRect l="-100000"/>' in _blip_fill(write_xlsx(wb, None, source))


def _book(**fields) -> Book:
    book = Book()
    book.sheet().drawings.append(_picture(**fields))
    return book


def test_a_crop_made_here_is_not_applied_twice(qapp):
    book = _book()
    book.ok("ledger.picture.crop", object_id=1, left=50)
    obj = book.sheet().drawings[0]
    assert obj.source_crop is None  # it is cut from the pixels
    assert _colors(obj) == [QUARTERS[1], QUARTERS[1], QUARTERS[2], QUARTERS[2]]
    saved = write_xlsx(book.workbook)
    assert "srcRect" not in _blip_fill(saved)


def test_a_crop_of_the_file_can_be_changed_and_undone(qapp):
    red, green, blue, yellow = QUARTERS
    book = _book(image_adjust={"crop": (0.5, 0.0, 0.0, 0.0)})
    book.ok("ledger.picture.crop", object_id=1, right=50)  # from the whole picture
    assert _colors(book.sheet().drawings[0]) == [red, red, yellow, yellow]
    book.ok("ledger.picture.adjust", object_id=1, brightness=0)
    assert _colors(book.sheet().drawings[0]) == [red, red, yellow, yellow]
    book.ok("ledger.picture.reset", object_id=1)
    obj = book.sheet().drawings[0]
    assert obj.source_crop is None
    assert _colors(obj) == [red, green, blue, yellow]
    assert obj.abs_rect[2] == 200  # the frame of the whole picture, at the same scale


@pytest.mark.parametrize("delete", [True, False])
def test_compressing_keeps_what_is_shown(qapp, delete):
    red, green, blue, yellow = QUARTERS
    book = _book(image_adjust={"crop": (0.5, 0.0, 0.0, 0.0)})
    book.ok("ledger.picture.compress", object_id=1, ppi=36, delete_cropped=delete)
    image = _painted(book.sheet().drawings[0])
    top, bottom = image.pixelColor(80, 30), image.pixelColor(80, 90)
    assert top.green() > 200 and top.red() < 60
    assert bottom.blue() > 200 and bottom.red() < 60
