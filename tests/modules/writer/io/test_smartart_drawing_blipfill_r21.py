# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The pictures in the shapes of a SmartArt drawing show in Quire (#1379)."""

from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QBuffer, QRectF
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath

from atboffice.drawing import dml_painter
from atboffice.drawing.dml import DmlFill, parse_fill_element
from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.models.document import Document, Paragraph
from atboffice.modules.writer.models.drawing import ShapeItem
from atboffice.vfs import etree as ET
from tests.modules.writer._word_r18 import docx, page_image, saved_part, shapes

A = "http://schemas.openxmlformats.org/drawingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
DGM = "http://schemas.openxmlformats.org/drawingml/2006/diagram"
DSP = "http://schemas.microsoft.com/office/drawing/2008/diagram"
PLACE = '<a:fillRect l="64000" t="64000" r="4000" b="7000"/>'
DRAWING_RELS = (
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    f'<Relationship Id="rId1" Type="{R}/image" Target="../media/image1.png"/></Relationships>'
)


def _png(color: str) -> bytes:
    image = QImage(8, 8, QImage.Format.Format_RGB32)
    image.fill(QColor(color))
    buffer = QBuffer()
    buffer.open(QBuffer.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(buffer.data().data())


def _drawing(place: str = PLACE, rid: str = "rId1") -> str:
    """One shape of 100 x 100 points at (50, 50), as in ``fdo78284.docx``."""
    return (
        f'<dsp:drawing xmlns:dsp="{DSP}" xmlns:a="{A}"><dsp:spTree><dsp:sp modelId="1"><dsp:spPr>'
        '<a:xfrm><a:off x="635000" y="635000"/><a:ext cx="1270000" cy="1270000"/></a:xfrm>'
        '<a:prstGeom prst="rect"/><a:blipFill dpi="0" rotWithShape="0">'
        f'<a:blip xmlns:r="{R}" r:embed="{rid}"/><a:srcRect/><a:stretch>{place}</a:stretch>'
        "</a:blipFill><a:ln><a:noFill/></a:ln></dsp:spPr></dsp:sp></dsp:spTree></dsp:drawing>"
    )


def _file(path: Path, drawing: str, drawing_rels: str | None = DRAWING_RELS) -> Path:
    body = (
        '<w:p><w:r><w:drawing><wp:inline><wp:extent cx="2540000" cy="2540000"/>'
        '<wp:docPr id="1" name="Diagram 1"/><a:graphic>'
        f'<a:graphicData uri="{DGM}"><dgm:relIds xmlns:dgm="{DGM}" r:dm="rId91"/>'
        "</a:graphicData></a:graphic></wp:inline></w:drawing></w:r></w:p>"
    )
    parts: dict[str, str | bytes] = {
        "word/diagrams/data1.xml": f'<dgm:dataModel xmlns:dgm="{DGM}"><dgm:ptLst/></dgm:dataModel>',
        "word/diagrams/drawing1.xml": drawing,
        "word/media/image1.png": _png("#FF0000"),
        "word/media/other.png": _png("#0000FF"),
    }
    if drawing_rels is not None:
        parts["word/diagrams/_rels/drawing1.xml.rels"] = drawing_rels
    # The document has an ``rId1`` of its own, which is not the one that is meant.
    rels = {
        "rId1": ("image", "media/other.png"),
        "rId91": ("diagramData", "diagrams/data1.xml"),
        "rId92": ("diagramDrawing", "diagrams/drawing1.xml"),
    }
    return docx(path, body, parts, rels)


def _fill(path: Path) -> DmlFill:
    (group,) = shapes(read_docx(path))
    item = group.children[0].item
    assert isinstance(item, ShapeItem)
    assert item.fill.kind == "blip"
    return item.fill


def test_a_picture_is_found_by_the_relationships_of_the_drawing(qapp: Any, tmp_path: Path) -> None:
    fill = _fill(_file(tmp_path / "a.docx", _drawing()))
    assert fill.image_bytes == _png("#FF0000")
    assert fill.fill_rect == pytest.approx((0.64, 0.64, 0.04, 0.07))


@pytest.mark.parametrize(("rid", "rels"), [("rId7", DRAWING_RELS), ("rId1", None)])
def test_a_picture_that_is_not_there_leaves_the_shape_empty(
    qapp: Any, tmp_path: Path, rid: str, rels: str | None
) -> None:
    path = _file(tmp_path / "a.docx", _drawing(rid=rid), rels)
    assert _fill(path).image_bytes is None
    page_image(read_docx(path))


def _red_box(image: QImage, scale: float) -> tuple[float, float, float, float]:
    """Left, top, width and height of what is red, in points."""
    found = [
        (x, y)
        for y in range(image.height())
        for x in range(image.width())
        if image.pixelColor(x, y).red() > 200 and image.pixelColor(x, y).green() < 60
    ]
    xs, ys = [x for x, _ in found], [y for _, y in found]
    box = (min(xs), min(ys), max(xs) - min(xs) + 1, max(ys) - min(ys) + 1)
    left, top, width, height = (v / scale for v in box)
    return left, top, width, height


def test_the_picture_is_painted_where_the_file_puts_it(qapp: Any, tmp_path: Path) -> None:
    whole = _red_box(*page_image(read_docx(_file(tmp_path / "a.docx", _drawing("<a:fillRect/>")))))
    part = _red_box(*page_image(read_docx(_file(tmp_path / "b.docx", _drawing()))))
    assert whole[2:] == pytest.approx((100.0, 100.0), abs=2.0)
    assert part[2:] == pytest.approx((32.0, 29.0), abs=2.0)
    assert (part[0] - whole[0], part[1] - whole[1]) == pytest.approx((64.0, 64.0), abs=2.0)


def test_saving_keeps_the_diagram_as_it_was(qapp: Any, tmp_path: Path) -> None:
    source, saved = _file(tmp_path / "a.docx", _drawing()), tmp_path / "b.docx"
    write_docx(read_docx(source), saved)
    with zipfile.ZipFile(source) as old, zipfile.ZipFile(saved) as new:
        assert set(old.namelist()) <= set(new.namelist())
        for name in old.namelist():
            if name.startswith(("word/diagrams/", "word/media/")):
                assert new.read(name) == old.read(name), name
        assert sorted(n for n in new.namelist() if "/media/" in n) == sorted(
            n for n in old.namelist() if "/media/" in n
        )


def _blip_fill(stretch: str) -> DmlFill:
    fill = parse_fill_element(
        ET.fromstring(f'<a:blipFill xmlns:a="{A}">{stretch}</a:blipFill>'), {}
    )
    assert fill is not None
    return fill


def test_only_a_place_of_its_own_is_kept() -> None:
    assert _blip_fill("<a:stretch><a:fillRect/></a:stretch>").fill_rect is None
    assert _blip_fill("<a:stretch/>").fill_rect is None
    assert _blip_fill("<a:tile/>").fill_rect is None
    beyond = _blip_fill('<a:stretch><a:fillRect l="-17000" r="-17000"/></a:stretch>').fill_rect
    assert beyond == pytest.approx((-0.17, 0.0, -0.17, 0.0))


def _painted(fill: DmlFill) -> QImage:
    image = QImage(40, 40, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    rect, path = QRectF(10, 10, 20, 20), QPainterPath()
    path.addRect(rect)
    painter = QPainter(image)
    dml_painter.paint_dml_fill(painter, path, rect, fill)
    painter.end()
    return image


def test_a_picture_larger_than_its_shape_is_cut_at_the_edge(qapp: Any) -> None:
    fill = DmlFill(kind="blip", image_bytes=_png("#FF0000"), fill_rect=(-0.5, -0.5, -0.5, -0.5))
    image = _painted(fill)
    assert image.pixelColor(20, 20) == image.pixelColor(11, 28) == QColor("#FF0000")
    assert image.pixelColor(7, 20) == image.pixelColor(20, 33) == QColor("white")


def test_no_room_for_a_picture_paints_nothing(qapp: Any) -> None:
    fill = DmlFill(kind="blip", image_bytes=_png("#FF0000"), fill_rect=(0.6, 0.0, 0.4, 0.0))
    assert _painted(fill).pixelColor(20, 20) == QColor("white")


def test_a_metafile_is_played(qapp: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    played = QImage(4, 4, QImage.Format.Format_RGB32)
    played.fill(QColor("#00FF00"))
    monkeypatch.setattr(dml_painter, "render_metafile_to_image", lambda _data: played)
    dml_painter._metafile_image.cache_clear()
    wmf = b"\xd7\xcd\xc6\x9a" + bytes(40)
    assert _painted(DmlFill(kind="blip", image_bytes=wmf)).pixelColor(20, 20) == QColor("#00FF00")
    junk = _painted(DmlFill(kind="blip", image_bytes=b"not a picture"))
    assert junk.pixelColor(20, 20) == QColor("white")
    dml_painter._metafile_image.cache_clear()


def test_a_new_shape_is_saved_with_the_place_of_its_picture(qapp: Any) -> None:
    fill = DmlFill(kind="blip", image_bytes=_png("#FF0000"), fill_rect=(0.25, 0.0, -0.1, 0.0))
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[ShapeItem(width=100.0, height=50.0, fill=fill)])]
    saved = saved_part(doc, "word/document.xml").decode()
    assert '<a:fillRect l="25000" r="-10000"/>' in saved or (
        '<a:fillRect l="25000" r="-10000" />' in saved
    )
