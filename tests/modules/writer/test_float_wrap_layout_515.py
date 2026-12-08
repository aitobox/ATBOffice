# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Image-text wrapping, float pagination anchoring, z-order and resize (#515)."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest
from PySide6.QtCore import QPointF

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.layout.pagination import paginate_document
from atboffice.modules.writer.layout.portions import layout_paragraph
from atboffice.modules.writer.layout.wrap import FloatBox, calculate_line_segments, polygon_span
from atboffice.modules.writer.models.document import Document, Paragraph, TextItem
from atboffice.modules.writer.models.drawing import (
    FloatProperties,
    PictureItem,
    PositionH,
    PositionV,
    WrapDist,
    WrapMode,
    WrapSide,
)
from atboffice.modules.writer.views import float_edit

TEXT = "Lorem ipsum dolor sit amet consectetur adipiscing elit sed do eiusmod tempor " * 8


def _box(x: float, y: float, w: float, h: float, mode: WrapMode, **kw) -> FloatBox:
    return FloatBox(
        x, y, w, h, mode, kw.pop("side", WrapSide.BOTH), kw.pop("dist", WrapDist()), **kw
    )


def test_wide_square_float_pushes_lines_below_instead_of_overlapping() -> None:
    fb = _box(0.0, 30.0, 400.0, 60.0, WrapMode.SQUARE, dist=WrapDist(0, 6, 9, 9))
    pl = layout_paragraph(
        Paragraph(runs=[TextItem(TEXT)]), 400.0, float_boxes=[fb], y_offset=0.0, col_left=0.0
    )
    for line in pl.lines:
        assert line.top + line.height <= fb.y or line.top >= fb.y + fb.h + fb.dist.bottom - 0.01


def test_wrap_side_both_flows_text_on_both_sides_of_a_centred_float() -> None:
    fb = _box(170.0, 0.0, 60.0, 80.0, WrapMode.SQUARE, dist=WrapDist(0, 0, 9, 9))
    pl = layout_paragraph(
        Paragraph(runs=[TextItem(TEXT)]), 400.0, float_boxes=[fb], y_offset=0.0, col_left=0.0
    )
    beside = [ln for ln in pl.lines if ln.top < fb.y + fb.h]
    lefts = [ln for ln in beside if ln.indent_left + ln.width <= fb.x]
    rights = [ln for ln in beside if ln.indent_left >= fb.x + fb.w]
    assert lefts and rights
    assert {round(ln.top, 2) for ln in lefts} & {round(ln.top, 2) for ln in rights}
    # Text order: the left span of a row comes before its right span.
    first_left = min(lefts, key=lambda ln: ln.top)
    same_row_right = next(ln for ln in rights if abs(ln.top - first_left.top) < 0.01)
    assert same_row_right.portions[0].char_offset > first_left.portions[0].char_offset
    assert pl.height == pytest.approx(max(ln.bottom for ln in pl.lines))


def test_largest_side_keeps_one_span() -> None:
    fb = _box(100.0, 0.0, 60.0, 80.0, WrapMode.SQUARE, side=WrapSide.LARGEST)
    segs = calculate_line_segments(0.0, 400.0, 10.0, 14.0, [fb])
    assert segs == [(169.0, 400.0)]


def test_tight_and_through_follow_the_wrap_polygon() -> None:
    # A diamond: near its top the outline is narrow, so more text fits than for a square.
    diamond = [(150.0, 0.0), (200.0, 50.0), (150.0, 100.0), (100.0, 50.0)]
    assert polygon_span(diamond, 0.0, 10.0) == pytest.approx((140.0, 160.0))
    assert polygon_span(diamond, 200.0, 210.0) is None
    tight = _box(100.0, 0.0, 100.0, 100.0, WrapMode.TIGHT, dist=WrapDist(0, 0, 0, 0))
    tight.polygon = diamond
    square = _box(100.0, 0.0, 100.0, 100.0, WrapMode.SQUARE, dist=WrapDist(0, 0, 0, 0))
    t_segs = calculate_line_segments(0.0, 400.0, 0.0, 10.0, [tight])
    s_segs = calculate_line_segments(0.0, 400.0, 0.0, 10.0, [square])
    assert t_segs[0][1] > s_segs[0][1]
    through = _box(100.0, 0.0, 100.0, 100.0, WrapMode.THROUGH, dist=WrapDist(0, 0, 0, 0))
    through.polygon = diamond
    assert calculate_line_segments(0.0, 400.0, 0.0, 10.0, [through]) == t_segs


def _float_pic(**fp_kw) -> PictureItem:
    return PictureItem(
        width=120.0,
        height=80.0,
        raw_data={"bytes": b"", "ext": "png"},
        float_pr=FloatProperties(
            wrap=fp_kw.pop("wrap", WrapMode.SQUARE),
            pos_h=fp_kw.pop("pos_h", PositionH(rel="column", offset=0.0)),
            pos_v=fp_kw.pop("pos_v", PositionV(rel="paragraph", offset=0.0)),
            **fp_kw,
        ),
    )


def test_float_moves_to_the_page_its_anchor_paragraph_lands_on() -> None:
    doc = Document()
    filler = [Paragraph(runs=[TextItem(f"Line {i}")]) for i in range(43)]
    pic = _float_pic()
    anchor = Paragraph(runs=[TextItem(TEXT * 3), pic])
    doc.main.blocks = [*filler, anchor]
    res = paginate_document(doc)
    anchor_pages = [
        i
        for i, pg in enumerate(res.pages)
        for reg in pg.regions
        for col in reg.columns
        for fr in col.fragments
        if fr.paragraph is anchor and fr.line_start_idx == 0
    ]
    float_pages = [
        i for i, pg in enumerate(res.pages) if any(b.item is pic for b in pg.float_boxes)
    ]
    assert len(float_pages) == 1
    assert float_pages == anchor_pages


def test_paragraph_relative_float_includes_space_before_and_body_top() -> None:
    doc = Document()
    first = Paragraph(runs=[TextItem("First")])
    pic = _float_pic(pos_v=PositionV(rel="paragraph", offset=0.0))
    second = Paragraph(runs=[TextItem("Second"), pic])
    second.p_pr.sp.before = 24.0
    doc.main.blocks = [first, second]
    res = paginate_document(doc)
    page = res.pages[0]
    frag = next(f for f in page.regions[0].columns[0].fragments if f.paragraph is second)
    fb = next(b for b in page.float_boxes if b.item is pic)
    assert fb.y == pytest.approx(page.body_top + frag.top, abs=0.5)


def test_floats_paint_in_z_order(qapp) -> None:
    from atboffice.modules.writer.views.canvas_view import WriterCanvasView

    view = WriterCanvasView()
    low = _box(0, 0, 10, 10, WrapMode.IN_FRONT, z_index=5, item=object())
    high = _box(0, 0, 10, 10, WrapMode.IN_FRONT, z_index=9, item=object())
    back = _box(0, 0, 10, 10, WrapMode.BEHIND, z_index=99, behind=True, item=object())
    page = view.pagination.pages[0]
    page.float_boxes = [high, back, low]
    order: list[FloatBox] = []
    view._paint_float_box = lambda painter, rect, pg, fb: order.append(fb)
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QImage, QPainter

    img = QImage(100, 100, QImage.Format.Format_ARGB32)
    painter = QPainter(img)
    try:
        view._paint_page_content(painter, QRectF(0, 0, 100, 100), page)
    finally:
        painter.end()
    assert order == [back, low, high]
    assert float_edit.float_at(page, QPointF(5, 5)) is high


def test_west_handle_resize_keeps_the_right_edge_of_an_aligned_float() -> None:
    pic = _float_pic(pos_h=PositionH(rel="margin", align="center"))
    box = (200.0, 100.0, 120.0, 80.0)
    drag = float_edit.FloatDrag(0, pic, "w", QPointF(200.0, 140.0), box)
    assert float_edit.apply_drag(drag, QPointF(180.0, 140.0))
    assert pic.width == pytest.approx(140.0)
    assert pic.float_pr.pos_h.align is None
    assert pic.float_pr.pos_h.offset + pic.width == pytest.approx(box[0] + box[2])


def test_through_wrap_and_polygon_round_trip(tmp_path: Path) -> None:
    doc = Document()
    poly = [(0.0, 0.0), (0.5, 1.0), (1.0, 0.0), (0.0, 0.0)]
    pic = _float_pic(wrap=WrapMode.THROUGH, side=WrapSide.RIGHT, wrap_polygon=poly)
    pic.raw_data = {"bytes": _png(), "ext": "png"}
    pic.image_part = "media/p.png"
    doc.main.blocks = [Paragraph(runs=[TextItem("x"), pic])]
    out = tmp_path / "through.docx"
    write_docx(doc, str(out))
    xml = zipfile.ZipFile(out).read("word/document.xml").decode()
    assert "wrapThrough" in xml and "wrapPolygon" in xml
    back = read_docx(str(out))
    r_pic = next(r for r in back.main.blocks[0].runs if isinstance(r, PictureItem))
    assert r_pic.float_pr.wrap == WrapMode.THROUGH
    assert r_pic.float_pr.side == WrapSide.RIGHT
    got = [(round(x, 4), round(y, 4)) for x, y in r_pic.float_pr.wrap_polygon]
    assert got == [(round(x, 4), round(y, 4)) for x, y in poly]


def _png() -> bytes:
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    from PySide6.QtGui import QColor, QImage

    img = QImage(8, 8, QImage.Format.Format_ARGB32)
    img.fill(QColor("#123456"))
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(data)


def test_picture_and_wordart_wrap_menus_offer_top_bottom_and_through(qapp) -> None:
    from atboffice.ui.shell.quire_window import QuireWindow

    win = QuireWindow()
    try:
        reg = win.action_registry
        for aid in ("wrap_top_bottom", "wrap_through"):
            assert reg.has_action(aid)
        win.insert_shape("rect")
        canvas = win.writer_view.canvas_view
        assert reg.trigger_action("wrap_top_bottom") is True
        assert canvas.selected_float().float_pr.wrap == WrapMode.TOP_BOTTOM
        assert reg.trigger_action("wrap_through") is True
        assert canvas.selected_float().float_pr.wrap == WrapMode.THROUGH
    finally:
        win.set_modified(False)
        win.close()
