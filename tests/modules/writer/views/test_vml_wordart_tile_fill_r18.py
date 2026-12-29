# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""VML WordArt filled with a picture, and lines of text in bands of their own (#1270)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.views.shape_painter import paint_shape
from tests.modules.writer._word_r18 import docx, saved_part, shapes

W, H = 213.0, 128.7
MESH = QColor("#4B0082")
LINES = "zero&#10;one&#10;more"


def _png(color: QColor) -> bytes:
    image = QImage(16, 16, QImage.Format.Format_RGB32)
    image.fill(color)
    for x in range(8):  # the left half of each tile is a little lighter
        for y in range(16):
            image.setPixelColor(x, y, color.lighter(130))
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(data.data())


def _doc(tmp_path: Path, fill: str, text: str = LINES, spt: int = 167, adj: int = 7259) -> Any:
    body = (
        f'<w:p><w:r><w:pict><v:shapetype id="_x0000_t{spt}" coordsize="21600,21600" o:spt="{spt}" '
        'path="m,l21600,m,21600r21600,e"><v:path textpathok="t"/><v:textpath on="t" fitshape="t" '
        f'xscale="t"/></v:shapetype><v:shape id="s1" type="#_x0000_t{spt}" style="'
        f'position:absolute;margin-left:0;margin-top:0;width:{W}pt;height:{H}pt" '
        f'adj="{adj}" stroked="f">{fill}'
        '<v:textpath style="font-family:&quot;Arial&quot;;font-size:20pt" fitpath="t" xscale="f" '
        f'string="{text}" trim="t"/></v:shape></w:pict></w:r></w:p>'
    )
    parts = {"word/media/mesh.png": _png(MESH)}
    return read_docx(
        docx(tmp_path / "wordart.docx", body, parts, {"rIdMesh": ("image", "media/mesh.png")})
    )


def _paint(doc: Any) -> QImage:
    image = QImage(int(W), int(H), QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    paint_shape(painter, shapes(doc)[0], QRectF(0, 0, W, H), 1.0)
    painter.end()
    return image


def _ink(image: QImage, rows: range) -> list[int]:
    """The columns with ink in ``rows``."""
    return [
        x
        for x in range(image.width())
        if any(image.pixelColor(x, y).lightness() < 128 for y in rows)
    ]


@pytest.mark.parametrize("kind", ["tile", "frame"])
def test_the_letters_show_the_picture(qapp: Any, tmp_path: Path, kind: str) -> None:
    image = _paint(_doc(tmp_path, f'<v:fill r:id="rIdMesh" o:title="Purple mesh" type="{kind}"/>'))
    colors = {
        image.pixelColor(x, y).name() for x in range(image.width()) for y in range(image.height())
    }
    assert {MESH.name(), MESH.lighter(130).name()} <= colors


def test_each_line_has_its_band_and_its_proportions(qapp: Any, tmp_path: Path) -> None:
    image = _paint(_doc(tmp_path, '<v:fill r:id="rIdMesh" type="tile"/>'))
    zero, one, more = (_ink(image, range(top, top + 30)) for top in (5, 49, 94))
    assert more[0] <= 2 and more[-1] >= W - 4  # the widest line fills the shape
    assert len(range(one[0], one[-1])) < len(range(zero[0], zero[-1])) < W - 10
    assert (one[0] + one[-1]) / 2 == pytest.approx(W / 2, abs=3)
    for gap in (41, 87):  # paper shows between the bands
        assert not _ink(image, range(gap, gap + 1))


@pytest.mark.parametrize(
    ("fill", "color"),
    [
        ('<v:fill color="#ff0000"/>', "#ff0000"),
        ('<v:fill r:id="rIdMissing" color="#ff0000" type="tile"/>', "#ff0000"),
    ],
)
def test_without_a_picture_the_colour_stays(
    qapp: Any, tmp_path: Path, fill: str, color: str
) -> None:
    doc = _doc(tmp_path, fill, "HHH", spt=136, adj=10800)
    assert "picture" not in shapes(doc)[0].raw_data["vml_wordart"]
    image = _paint(doc)
    names = [image.pixelColor(x, 60).name() for x in range(int(W))]
    assert color in names


def test_the_fill_survives_saving(qapp: Any, tmp_path: Path) -> None:
    doc = _doc(tmp_path, '<v:fill r:id="rIdMesh" o:title="Purple mesh" type="tile"/>')
    saved = saved_part(doc, "word/document.xml")
    assert b'type="tile"' in saved and b"Purple mesh" in saved
    assert saved_part(doc, "word/media/mesh.png") == _png(MESH)
