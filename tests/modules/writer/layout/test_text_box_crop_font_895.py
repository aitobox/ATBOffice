# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Text cut at a text box's insets, crop marks behind headers, declared fonts (#895)."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.layout.shape_text import layout_shape_text, text_clip
from atboffice.modules.writer.models.document import Document, Paragraph, Story, TextItem, reindex
from atboffice.modules.writer.models.drawing import ShapeItem
from atboffice.modules.writer.models.table import create_simple_table
from atboffice.modules.writer.views.canvas_view import WriterCanvasView
from atboffice.modules.writer.views.shape_painter import paint_shape
from atboffice.utils import font_registry

CRAFT = Path(__file__).resolve().parents[3] / "docs/word/craft"
INSETS = (10.0, 8.0, 12.0, 9.0)


def _box(text: str, height: float = 60.0, **kwargs) -> ShapeItem:
    story = Story(kind="textbox", blocks=[Paragraph(runs=[TextItem(text)])])
    return ShapeItem(width=120.0, height=height, insets=INSETS, story=story, **kwargs)


def _painted(shape: ShapeItem, scale: float = 2.0) -> set[tuple[int, int]]:
    """Points of the box where text was painted; every line is a solid block."""
    image = QImage(400, 400, QImage.Format.Format_RGB32)
    image.fill(0xFFFFFF)
    painter = QPainter(image)

    def line(p, origin, layout, x, y) -> None:
        width = max(layout.width, 1.0) + 40.0  # wider than any box
        at = QRectF((x - 20.0) * scale, y * scale, width * scale, layout.height * scale)
        p.fillRect(at.translated(origin), QColor("#000000"))

    paint_shape(
        painter, shape, QRectF(20, 20, shape.width * scale, shape.height * scale), scale, line
    )
    painter.end()
    return {
        (x, y)
        for x in range(400)
        for y in range(400)
        if image.pixelColor(x, y) == QColor("#000000")
    }


def _bounds(points: set[tuple[int, int]]) -> tuple[float, float, float, float]:
    xs, ys = [p[0] - 20 for p in points], [p[1] - 20 for p in points]
    return min(xs) / 2, min(ys) / 2, (max(xs) + 1) / 2, (max(ys) + 1) / 2


def test_shape_text_is_cut_at_the_insets(qapp):
    assert _bounds(_painted(_box("word " * 60))) == pytest.approx((10, 8, 108, 51), abs=0.6)


def test_shape_text_direction_turns_the_insets(qapp):
    shape = _box("word " * 60, text_dir="vert")
    # The text runs downwards: its left inset is at the top of the frame.
    assert _bounds(_painted(shape)) == pytest.approx((9, 10, 112, 48), abs=0.6)


def test_shape_text_that_fits_is_not_cut(qapp):
    line = layout_shape_text(_box("one line"))[0].layout.height
    # A stand-in font a sliver taller than the original must not lose its descenders.
    tight = _box("one line", height=8.0 + 9.0 + line * 0.9)
    layout_shape_text(tight)
    _x, y, _w, h = text_clip(tight, layout_shape_text(tight))
    assert (y, h) == (0.0, tight.height)
    grown = _box("word " * 60, autofit="shape")
    assert _bounds(_painted(grown))[3] > 60.0  # a shape that grows with its text cuts nothing


def test_shape_text_that_never_wraps_reaches_the_frame(qapp):
    shape = _box("word " * 60, text_wrap="none")
    x, _y, w, _h = text_clip(shape, layout_shape_text(shape))
    assert (x, w) == (0.0, 120.0)


# -- crop marks ----------------------------------------------------------------------------


def _crop_ink(header_rows: int) -> tuple[QImage, WriterCanvasView, QRectF]:
    doc = Document()
    doc.main = Story(kind="main", blocks=[Paragraph(runs=[TextItem("body")])])
    if header_rows:
        table = create_simple_table(header_rows, 1, width=400.0)
        doc.hf["h1"] = Story(kind="header", blocks=[table, Paragraph()])
        doc.sect.refs.setdefault("hdr", {})["default"] = "h1"
    reindex(doc)
    canvas = WriterCanvasView()
    canvas.set_document(doc)
    page = canvas.pagination.pages[0]
    rect = QRectF(0, 0, canvas.pt_to_px(page.width), canvas.pt_to_px(page.height))
    image = QImage(int(rect.width()), int(rect.height()), QImage.Format.Format_RGB32)
    image.fill(0xFFFFFF)
    painter = QPainter(image)
    canvas._paint_page_crop_marks(painter, rect, page)
    painter.end()
    return image, canvas, rect


def _inked(image: QImage, x0: int, y0: int, x1: int, y1: int) -> bool:
    white = QColor("#FFFFFF")
    return any(
        image.pixelColor(x, y) != white
        for x in range(max(0, x0), min(image.width(), x1))
        for y in range(max(0, y0), min(image.height(), y1))
    )


def test_crop_marks_do_not_cross_a_header_table(qapp):
    for rows, crossed in ((0, True), (8, False)):
        image, canvas, _rect = _crop_ink(rows)
        page = canvas.pagination.pages[0]
        left = int(canvas.pt_to_px(page.body_left))
        top = int(canvas.pt_to_px(page.section.mt))
        assert _inked(image, left - 1, top - 14, left + 20, top + 2) == crossed
        # What lies beside the table and at the bottom of the page is still drawn.
        assert _inked(image, left - 14, top - 2, left - 8, top + 2)
        bottom = image.height() - int(canvas.pt_to_px(page.section.mb))
        assert _inked(image, left - 2, bottom, left + 2, bottom + 12)


def test_crop_marks_of_the_reported_document(qapp):
    canvas = WriterCanvasView()
    canvas.set_document(
        read_docx((CRAFT / "openxml-sdk__15ef959ac3e1__Comment035.docx").read_bytes())
    )
    page = canvas.pagination.pages[0]
    rect = QRectF(0, 0, canvas.pt_to_px(page.width), canvas.pt_to_px(page.height))
    table = next(f.table_layout for f in page.header.fragments if f.table_layout is not None)
    top = canvas.pt_to_px(page.section.mt)
    corner = QRectF(canvas.pt_to_px(page.body_left + table.x + 5.0), top - 5, 20, 10)
    assert canvas._header_footer_ink(rect, page).contains(corner)


# -- font table -----------------------------------------------------------------------------


@pytest.fixture
def _fresh_fonts(monkeypatch):
    from atboffice.modules.writer.layout import portions

    monkeypatch.setattr(font_registry, "_DECLARED_DESIGNS", {})
    monkeypatch.setattr(font_registry, "_TEXT_FAMILIES_CACHE", {})
    monkeypatch.setattr(portions, "_measured_family_cache", {})


def test_font_table_class_picks_a_serif_stand_in(qapp, _fresh_fonts):
    from atboffice.modules.writer.layout.portions import _measured_family

    assert font_registry.document_font_design("Algerian") == "sans"
    sans = _measured_family("Algerian")
    doc = read_docx((CRAFT / "openxml-sdk__c2b7024786e1__complex2010.docx").read_bytes())
    assert doc.props["font_classes"]["Algerian"] == "decorative"
    assert font_registry.document_font_design("Algerian") == "serif"
    assert font_registry.font_design("Algerian") == "sans"  # slides and sheets are not affected
    # Measured and painted with the same face as Times New Roman.
    assert _measured_family("Algerian") == _measured_family("Times New Roman") != sans
    assert font_registry.document_font_design("Verdana") == "sans"
    assert font_registry.document_font_design("Forte") == "sans"  # w:family "script"


def test_font_table_does_not_override_what_a_name_says(_fresh_fonts):
    declare = font_registry.declare_font_classes
    assert declare({"Fancy Mono": "roman", "Plain Sans": "decorative"}) == []
    assert font_registry.document_font_design("Fancy Mono") == "mono"
    assert font_registry.document_font_design("Plain Sans") == "sans"
    assert declare({"Bookish": "roman", "Swissy": "swiss"}) == ["Bookish"]
    assert declare({"Bookish": "roman"}) == []


def test_font_table_classes_survive_a_save(qapp, _fresh_fonts):
    data = (CRAFT / "openxml-sdk__c2b7024786e1__complex2010.docx").read_bytes()
    doc = read_docx(data)
    saved = write_docx(doc)
    with zipfile.ZipFile(io.BytesIO(data)) as a, zipfile.ZipFile(io.BytesIO(saved)) as b:
        assert b.read("word/fontTable.xml") == a.read("word/fontTable.xml")
    new = Document()
    new.props["fonts"] = ["Algerian", "Other"]
    new.props["font_classes"] = {"Algerian": "decorative"}
    again = read_docx(write_docx(new))
    assert again.props["font_classes"] == {"Algerian": "decorative"}
