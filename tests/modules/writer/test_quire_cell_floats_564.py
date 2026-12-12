# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Floats in table cells and headers/footers are laid out, painted and hit-tested (#564)."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF
from PySide6.QtGui import QColor, QImage

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.layout.pagination import paginate_document
from atboffice.modules.writer.models.document import (
    Cell,
    Document,
    Paragraph,
    Row,
    Story,
    Table,
    TextItem,
    reindex,
)
from atboffice.modules.writer.models.drawing import (
    FloatProperties,
    PictureItem,
    PositionH,
    PositionV,
    WrapDist,
    WrapMode,
)
from atboffice.modules.writer.views import float_edit

TEXT = "Lorem ipsum dolor sit amet consectetur adipiscing elit sed do eiusmod tempor " * 6


def _png() -> bytes:
    img = QImage(8, 8, QImage.Format.Format_ARGB32)
    img.fill(QColor(200, 30, 30))
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    buf.close()
    return bytes(ba.data())


def _logo(wrap: WrapMode = WrapMode.IN_FRONT, name: str = "logo.png", **pos) -> PictureItem:
    return PictureItem(
        name=name,
        width=60.0,
        height=40.0,
        raw_data={"bytes": _png(), "ext": "png"},
        image_part=f"media/{name}",
        float_pr=FloatProperties(
            wrap=wrap,
            pos_h=pos.pop("pos_h", PositionH(rel="column", offset=10.0)),
            pos_v=pos.pop("pos_v", PositionV(rel="paragraph", offset=4.0)),
            dist=WrapDist(0.0, 0.0, 0.0, 0.0),
        ),
    )


def _cell_table(*runs) -> Table:
    return Table(
        grid=[200.0, 200.0],
        rows=[
            Row(
                cells=[
                    Cell(blocks=[Paragraph(runs=[TextItem("Company"), *runs])]),
                    Cell(blocks=[Paragraph(runs=[TextItem("Address")])]),
                ]
            )
        ],
    )


def _letterhead_doc(logo: PictureItem) -> Document:
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem("Dear reader")])]
    doc.hf["rHdr"] = Story(kind="hdr", blocks=[_cell_table(logo), Paragraph()])
    doc.sect.refs = {"hdr": {"default": "rHdr"}}
    reindex(doc)
    return doc


def test_float_in_body_table_cell_is_laid_out_relative_to_the_cell(qapp) -> None:
    pic = _logo()
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem("Before")]), _cell_table(pic)]
    reindex(doc)
    page = paginate_document(doc).pages[0]
    fb = next((b for b in page.float_boxes if b.item is pic), None)
    assert fb is not None
    col = page.regions[0].columns[0]
    frag = next(f for f in col.fragments if f.table_layout is not None)
    cell = frag.table_layout.rows[0].cells[0]
    cell_inner_x = page.body_left + col.left + frag.table_layout.x + cell.x + cell.mar_l
    assert fb.x == pytest.approx(cell_inner_x + 10.0, abs=0.5)
    assert fb.y >= page.body_top + col.top + frag.top
    assert (fb.w, fb.h) == (60.0, 40.0)


def test_float_in_header_table_is_laid_out(qapp) -> None:
    pic = _logo()
    doc = _letterhead_doc(pic)
    page = paginate_document(doc).pages[0]
    assert page.header is not None
    fb = next((b for b in page.header.float_boxes if b.item is pic), None)
    assert fb is not None
    assert page.header.y <= fb.y < page.body_top + 40.0


def test_letterhead_docx_round_trip_keeps_the_header_logo_laid_out(qapp) -> None:
    doc = _letterhead_doc(_logo())
    reread = read_docx(write_docx(doc))
    page = paginate_document(reread).pages[0]
    assert page.header is not None
    pics = [b for b in page.header.float_boxes if isinstance(b.item, PictureItem)]
    assert len(pics) == 1
    assert pics[0].w == pytest.approx(60.0, abs=0.5)


def test_cell_float_is_painted(qapp) -> None:
    from atboffice.modules.writer.views.canvas_view import WriterCanvasView

    pic = _logo()
    view = WriterCanvasView()
    doc = Document()
    doc.main.blocks = [_cell_table(pic)]
    reindex(doc)
    view.set_document(doc)
    painted: list = []
    view._paint_float_box = lambda painter, rect, pg, fb: painted.append(fb.item)
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QPainter

    img = QImage(800, 1100, QImage.Format.Format_ARGB32)
    painter = QPainter(img)
    try:
        view._paint_page_content(painter, QRectF(0, 0, 800, 1100), view.pagination.pages[0])
    finally:
        painter.end()
    assert pic in painted


def test_square_header_float_pushes_body_text_aside(qapp) -> None:
    pic = PictureItem(
        name="mark.png",
        width=150.0,
        height=200.0,
        raw_data={"bytes": _png(), "ext": "png"},
        image_part="media/mark.png",
        float_pr=FloatProperties(
            wrap=WrapMode.SQUARE,
            pos_h=PositionH(rel="margin", offset=0.0),
            pos_v=PositionV(rel="page", offset=100.0),
            dist=WrapDist(0.0, 0.0, 9.0, 9.0),
        ),
    )
    doc = Document()
    body = Paragraph(runs=[TextItem(TEXT)])
    doc.main.blocks = [body]
    doc.hf["rHdr"] = Story(kind="hdr", blocks=[Paragraph(runs=[pic])])
    doc.sect.refs = {"hdr": {"default": "rHdr"}}
    reindex(doc)
    page = paginate_document(doc).pages[0]
    fb = next(b for b in page.header.float_boxes if b.item is pic)
    assert any(b is fb for b in page.hf_wrap_boxes)
    col = page.regions[0].columns[0]
    frag = next(f for f in col.fragments if f.paragraph is body)
    top = page.body_top + col.top + frag.top
    beside = [ln for ln in frag.lines if top + ln.top < fb.y + fb.h and top + ln.bottom > fb.y]
    assert beside
    for ln in beside:
        assert page.body_left + ln.indent_left >= fb.x + fb.w + 8.9


def test_objects_in_cells_and_headers_can_be_hit_and_deleted(qapp) -> None:
    from atboffice.modules.writer.views.canvas_view import WriterCanvasView

    body_pic = _logo(name="cell.png")
    inline_pic = PictureItem(
        name="inline.png",
        width=30.0,
        height=20.0,
        raw_data={"bytes": _png(), "ext": "png"},
        image_part="media/inline.png",
    )
    hdr_pic = _logo(name="hdr.png")
    doc = Document()
    doc.main.blocks = [
        _cell_table(body_pic),
        Table(grid=[300.0], rows=[Row(cells=[Cell(blocks=[Paragraph(runs=[inline_pic])])])]),
    ]
    doc.hf["rHdr"] = Story(kind="hdr", blocks=[_cell_table(hdr_pic), Paragraph()])
    doc.sect.refs = {"hdr": {"default": "rHdr"}}
    reindex(doc)
    view = WriterCanvasView()
    view.set_document(doc)
    page = view.pagination.pages[0]

    fb = next(b for b in page.float_boxes if b.item is body_pic)
    hit = float_edit.float_at(page, QPointF(fb.x + 5, fb.y + 5))
    assert hit is not None and hit.item is body_pic
    inline = float_edit.box_for_item(page, inline_pic)
    assert inline is not None
    assert float_edit.float_at(page, QPointF(inline.x + 2, inline.y + 2)).item is inline_pic

    # Header objects are hit only while the header is being edited, as in Word.
    hfb = next(b for b in page.header.float_boxes if b.item is hdr_pic)
    pt = QPointF(hfb.x + 5, hfb.y + 5)
    body_hit = float_edit.float_at(page, pt)
    assert body_hit is None or body_hit.item is not hdr_pic
    assert float_edit.float_at(page, pt, hf_kind="hdr").item is hdr_pic

    view.hf_edit_kind = "hdr"
    view.select_float(0, hdr_pic)
    assert view._selected_float_box() is not None
    assert view.delete_selected_float()
    view.refresh_layout()
    assert not any(b.item is hdr_pic for b in view.pagination.pages[0].header.float_boxes)

    view.hf_edit_kind = None
    view.select_float(0, body_pic)
    assert view.delete_selected_float()
    assert not any(r is body_pic for r in doc.main.blocks[0].rows[0].cells[0].blocks[0].runs)
