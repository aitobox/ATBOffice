# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Page backgrounds filled with a two-colour VML pattern (#1295)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.models.document import Document
from atboffice.modules.writer.views.canvas_view import WriterCanvasView
from tests.modules.writer._word_r18 import docx, paragraph, saved_part

BLACK, WHITE = QColor("black"), QColor("white")


def _mask(white: QColor = WHITE) -> bytes:
    """Word's 25% pattern: 8 by 8 pixels, a quarter of them black."""
    image = QImage(8, 8, QImage.Format.Format_ARGB32)
    for y in range(8):
        for x in range(8):
            image.setPixelColor(x, y, BLACK if x % 4 == (y % 2) * 2 else white)
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(data.data())


def _doc(tmp_path: Path, fill: str, color: str = "black") -> Document:
    path = docx(
        tmp_path / "pattern.docx",
        paragraph("text"),
        {"word/media/mask.png": _mask()},
        {"rIdMask": ("image", "media/mask.png")},
    )
    background = (
        f'<w:background w:color="000000"><v:background fillcolor="{color}">'
        f'<v:fill r:id="rIdMask" {fill}/></v:background></w:background>'
    )
    import zipfile

    with zipfile.ZipFile(path) as old:
        content = {name: old.read(name) for name in old.namelist()}
    part = "word/document.xml"
    content[part] = content[part].replace(b"<w:body>", background.encode() + b"<w:body>")
    with zipfile.ZipFile(path, "w") as new:
        for name, data in content.items():
            new.writestr(name, data)
    return read_docx(path)


def _background(doc: Document) -> QImage:
    image = QImage(64, 64, QImage.Format.Format_RGB32)
    painter = QPainter(image)
    WriterCanvasView(doc)._paint_page_background(painter, QRectF(0, 0, 64, 64))
    painter.end()
    return image


def _names(image: QImage) -> list[str]:
    return [image.pixelColor(x, y).name() for y in range(64) for x in range(64)]


def test_two_equal_colours_are_one_solid_colour(qapp: Any, tmp_path: Path) -> None:
    doc = _doc(tmp_path, 'color2="black" type="pattern"')
    assert (doc.background.kind, doc.background.color) == ("solid", "#000000")
    assert set(_names(_background(doc))) == {"#000000"}


def test_the_pattern_has_the_colours_of_the_file_and_repeats(qapp: Any, tmp_path: Path) -> None:
    image = _background(_doc(tmp_path, 'color2="#00ff00" type="pattern"', "#ff0000"))
    names = _names(image)
    assert set(names) == {"#ff0000", "#00ff00"}
    # Black pixels of the mask take the first colour, and a tile is as large as the mask.
    assert names.count("#ff0000") == 64 * 64 // 4
    assert [image.pixelColor(x, 0).name() == "#ff0000" for x in range(8)] == [
        True,
        *[False] * 3,
    ] * 2
    assert image.copy(0, 0, 8, 8) == image.copy(40, 24, 8, 8)


def test_the_second_colour_is_white_when_left_out(qapp: Any, tmp_path: Path) -> None:
    image = _background(_doc(tmp_path, 'type="pattern"', "#ff0000"))
    assert set(_names(image)) == {"#ff0000", "#ffffff"}


def test_what_is_see_through_is_background(qapp: Any, tmp_path: Path) -> None:
    doc = _doc(tmp_path, 'color2="#00ff00" type="pattern"', "#ff0000")
    whole = _background(doc)
    doc.background.image_bytes = _mask(QColor(0, 0, 0, 0))
    assert _background(doc) == whole


def test_a_missing_picture_leaves_the_first_colour(qapp: Any, tmp_path: Path) -> None:
    doc = _doc(tmp_path, 'color2="#00ff00" type="pattern"', "#ff0000")
    doc.background.image_bytes = b"no picture"
    assert set(_names(_background(doc))) == {"#ffffff"}  # the paper; nothing fails


@pytest.mark.parametrize("kind", ["tile", "frame"])
def test_other_pictures_keep_their_own_colours(qapp: Any, tmp_path: Path, kind: str) -> None:
    doc = _doc(tmp_path, f'color2="#00ff00" type="{kind}"', "#ff0000")
    assert not doc.background.blip_mask
    assert doc.background.blip_tile == (kind == "tile")
    image = _background(doc)
    assert {"#000000", "#ffffff"} >= {image.pixelColor(0, 0).name(), image.pixelColor(63, 0).name()}


def test_the_background_is_saved_as_it_was(qapp: Any, tmp_path: Path) -> None:
    doc = _doc(tmp_path, 'color2="black" type="pattern"')
    saved = saved_part(doc, "word/document.xml")
    assert b'type="pattern"' in saved and b'color2="black"' in saved
    assert saved_part(doc, "word/media/mask.png") == _mask()
