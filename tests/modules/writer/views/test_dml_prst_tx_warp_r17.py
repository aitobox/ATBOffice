# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""DrawingML WordArt in Quire is bent by its preset (#1247)."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.common.wordart_textpath import fitted_text_path, textpath_font
from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.models.document import Document
from atboffice.modules.writer.models.drawing import ShapeItem
from atboffice.modules.writer.views.shape_painter import paint_shape

NS = (
    'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
    'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
    'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape"'
)
WIDTH, HEIGHT = 510, 57
GUIDES = '<a:gd name="adj1" fmla="val 12500"/><a:gd name="adj2" fmla="val 0"/>'
LINES = ("abc Transform", "This is a longer second line.")


def _warp(preset: str, guides: str = "") -> str:
    return f'<a:prstTxWarp prst="{preset}"><a:avLst>{guides}</a:avLst></a:prstTxWarp>'


def _docx(path: Path, warp: str, lines: tuple[str, ...] = LINES, height: int = HEIGHT) -> Path:
    r_pr = '<w:rPr><w:b/><w:color w:val="0000FF"/><w:sz w:val="28"/></w:rPr>'
    body = "".join(
        f'<w:p><w:pPr><w:jc w:val="right"/></w:pPr><w:r>{r_pr}<w:t>{line}</w:t></w:r></w:p>'
        for line in lines
    )
    size = f'cx="{WIDTH * 12700}" cy="{height * 12700}"'
    document = (
        f"<w:document {NS}><w:body><w:p><w:r><w:drawing><wp:inline><wp:extent {size}/>"
        '<wp:docPr id="1" name="Text Box 1"/><a:graphic><a:graphicData '
        'uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape"><wps:wsp>'
        f'<wps:cNvSpPr txBox="1"/><wps:spPr><a:xfrm><a:off x="0" y="0"/><a:ext {size}/></a:xfrm>'
        '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></wps:spPr>'
        f"<wps:txbx><w:txbxContent>{body}</w:txbxContent></wps:txbx>"
        f'<wps:bodyPr lIns="0" tIns="0" rIns="0" bIns="0">{warp}</wps:bodyPr></wps:wsp>'
        "</a:graphicData></a:graphic></wp:inline></w:drawing></w:r></w:p></w:body></w:document>"
    )
    plain = io.BytesIO()
    write_docx(Document(), plain)
    with zipfile.ZipFile(plain) as old, zipfile.ZipFile(path, "w") as new:
        for name in old.namelist():
            new.writestr(name, document if name == "word/document.xml" else old.read(name))
    return path


def _shape(doc: Document) -> ShapeItem:
    return next(r for p in doc.main.blocks for r in p.runs if isinstance(r, ShapeItem))


def _paint(path: Path) -> tuple[QImage, list[Any]]:
    """The painted shape, and the lines it left to the canvas to paint."""
    doc = read_docx(path)
    shape = _shape(doc)
    image = QImage(WIDTH + 40, int(shape.height) + 40, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    plain: list[Any] = []
    painter = QPainter(image)
    paint_shape(
        painter,
        shape,
        QRectF(20, 20, shape.width, shape.height),
        1.0,
        paint_line=lambda _p, _o, line, _x, _y: plain.append(line),
        doc=doc,
    )
    painter.end()
    return image, plain


def _ink(image: QImage, left: int, right: int) -> tuple[int, int, int, int]:
    """Bounds of the blue letters between two columns."""
    found = [
        (x, y)
        for x in range(left, right)
        for y in range(image.height())
        if image.pixelColor(x, y).red() < 100 and image.pixelColor(x, y).blue() > 200
    ]
    xs, ys = [x for x, _y in found], [y for _x, y in found]
    return min(xs), min(ys), max(xs), max(ys)


def test_the_double_wave_fills_the_box_in_the_colour_of_the_text(qapp: Any, tmp_path: Path) -> None:
    image, plain = _paint(_docx(tmp_path / "a.docx", _warp("textDoubleWave1", GUIDES)))
    assert not plain
    left, top, right, bottom = _ink(image, 0, image.width())
    assert left <= 23 and right >= 20 + WIDTH - 4
    assert top >= 18 and bottom <= 20 + HEIGHT + 1
    # One line: high at 1/8 and 5/8 of the width, low at 3/8 and 7/8.
    one, _ = _paint(_docx(tmp_path / "b.docx", _warp("textDoubleWave1", GUIDES), ("n" * 40,)))
    tops = [_ink(one, 20 + WIDTH * k // 8 - 8, 20 + WIDTH * k // 8 + 8)[1] for k in (1, 3, 5, 7)]
    assert min(tops[1], tops[3]) - max(tops[0], tops[2]) >= 9


def test_the_shorter_line_stands_at_its_side(qapp: Any, tmp_path: Path) -> None:
    image, _ = _paint(_docx(tmp_path / "a.docx", _warp("textPlain")))
    upper = image.copy(0, 0, image.width(), 20 + HEIGHT // 3)
    left, _top, right, _bottom = _ink(upper, 0, image.width())
    assert left > 20 + WIDTH * 0.4
    assert right >= 20 + WIDTH - 6


@pytest.mark.parametrize("preset", ["textArchUp", "textArchDown", "textWave1"])
def test_other_presets(qapp: Any, tmp_path: Path, preset: str) -> None:
    source = _docx(tmp_path / "a.docx", _warp(preset), ("Transform the text",), 200)
    image, plain = _paint(source)
    assert not plain
    _left, top, _right, bottom = _ink(image, 0, image.width())
    assert bottom - top > 25  # higher than a level line of 14 points


@pytest.mark.parametrize("warp", ["", _warp("textNoShape"), _warp("textRingInside")])
def test_text_without_a_bend_stays_with_the_canvas(qapp: Any, tmp_path: Path, warp: str) -> None:
    source = _docx(tmp_path / "a.docx", warp)
    assert len(_paint(source)[1]) == 2
    if "RingInside" not in warp:
        assert "dml_text_warp" not in _shape(read_docx(source)).raw_data


def test_the_warp_is_saved(qapp: Any, tmp_path: Path) -> None:
    doc = read_docx(_docx(tmp_path / "a.docx", _warp("textDoubleWave1", GUIDES)))
    want = {"preset": "textDoubleWave1", "guides": {"adj1": 12500.0, "adj2": 0.0}}
    assert _shape(doc).raw_data["dml_text_warp"] == want
    for name in ("kept", "rebuilt"):  # with the XML it was read with, and from the model alone
        write_docx(doc, tmp_path / f"{name}.docx")
        assert _shape(read_docx(tmp_path / f"{name}.docx")).raw_data["dml_text_warp"] == want
        _shape(doc).raw_xml = None


def test_a_guide_that_is_no_value_is_left_out(qapp: Any, tmp_path: Path) -> None:
    bad = _warp(
        "textWave1", '<a:gd name="adj1" fmla="*/ w 1 2"/><a:gd name="adj2" fmla="val nan"/>'
    )
    shape = _shape(read_docx(_docx(tmp_path / "a.docx", bad)))
    assert shape.raw_data["dml_text_warp"] == {"preset": "textWave1", "guides": {}}


def test_lines_of_a_block_keep_their_distance(qapp: Any) -> None:
    font, box = textpath_font("Arial"), QRectF(0, 0, 100, 100)
    path = fitted_text_path("xxx\nxxx", font, box, trim=True, align="l", block=True)
    rects = [p.boundingRect() for p in path.toSubpathPolygons()]
    assert path.boundingRect().top() == pytest.approx(0.0, abs=0.1)
    assert path.boundingRect().bottom() == pytest.approx(100.0, abs=0.1)
    first = max(r.bottom() for r in rects if r.center().y() < 50)
    second = min(r.top() for r in rects if r.center().y() > 50)
    assert second - first > 20


def test_hidden_text_is_not_drawn(qapp: Any, tmp_path: Path) -> None:
    hidden = "Shown</w:t></w:r><w:r><w:rPr><w:vanish/></w:rPr><w:t>HIDDEN"
    want = _paint(_docx(tmp_path / "a.docx", _warp("textPlain"), ("Shown",)))[0]
    assert _paint(_docx(tmp_path / "b.docx", _warp("textPlain"), (hidden,)))[0] == want


def test_tracked_changes_are_drawn_as_plain_text(qapp: Any, tmp_path: Path) -> None:
    deleted = (
        'Shown</w:t></w:r><w:del w:id="1" w:author="A"><w:r><w:delText>GONE</w:delText></w:r>'
        "</w:del><w:r><w:t>."
    )
    assert _paint(_docx(tmp_path / "a.docx", _warp("textPlain"), (deleted,)))[1]


def test_a_paragraph_that_wraps_stays_one_line(qapp: Any, tmp_path: Path) -> None:
    long = "words " * 30 + "end"
    image, plain = _paint(_docx(tmp_path / "a.docx", _warp("textPlain"), (long,)))
    assert not plain
    rows = [
        any(image.pixelColor(x, y).lightness() < 200 for x in range(image.width()))
        for y in range(20, 20 + HEIGHT)
    ]
    assert all(rows[3:-3])  # no gap between lines
