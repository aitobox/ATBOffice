# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Wrap outlines, inline-to-floating position, rotation/effect extents, exact spacing (#567)."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QBuffer, QIODevice, QRectF
from PySide6.QtGui import QColor, QImage, QPainter, QPolygonF

from atboffice.modules.writer.layout.wrap import (
    FloatBox,
    calculate_line_segments,
    resolve_float_box,
)
from atboffice.modules.writer.models.document import (
    BreakItem,
    Document,
    Paragraph,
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
    WrapSide,
)
from atboffice.modules.writer.views import canvas_object_commands, float_edit

TEXT = "Lorem ipsum dolor sit amet consectetur adipiscing elit sed do eiusmod tempor " * 8


def _png(image: QImage) -> bytes:
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buf, "PNG")
    return bytes(buf.data())


def _triangle_png(w: int = 100, h: int = 100) -> bytes:
    """Opaque right triangle: the top-right corner, left edge running diagonally."""
    img = QImage(w, h, QImage.Format.Format_ARGB32)
    img.fill(QColor(0, 0, 0, 0))
    painter = QPainter(img)
    painter.setPen(QColor("red"))
    painter.setBrush(QColor("red"))
    painter.drawPolygon(
        QPolygonF(
            [
                QRectF(0, 0, w, h).topLeft(),
                QRectF(0, 0, w, h).topRight(),
                QRectF(0, 0, w, h).bottomRight(),
            ]
        )
    )
    painter.end()
    return _png(img)


def _red_png(w: int, h: int) -> bytes:
    """A solid pure-blue picture (spelling marks are red, so blue is easy to find)."""
    img = QImage(w, h, QImage.Format.Format_RGB32)
    img.fill(QColor(0, 0, 255))
    return _png(img)


def _canvas(doc: Document):
    from atboffice.modules.writer.views.canvas_view import WriterCanvasView

    reindex(doc)
    view = WriterCanvasView()
    view.resize(900, 700)
    view.set_document(doc)
    return view


# ---------------------------------------------------------------- Q7 wrap outlines


@pytest.mark.parametrize("command", ["wrap_tight", "wrap_through"])
def test_tight_and_through_build_a_wrap_outline_from_the_picture(qapp, command) -> None:
    pic = PictureItem(
        name="tri.png",
        width=144.0,
        height=144.0,
        raw_data={"bytes": _triangle_png(), "ext": "png"},
        image_part="media/tri.png",
        float_pr=FloatProperties(
            wrap=WrapMode.SQUARE,
            pos_h=PositionH(rel="page", offset=200.0),
            pos_v=PositionV(rel="page", offset=200.0),
        ),
    )
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[pic, TextItem(TEXT)])]
    view = _canvas(doc)
    view.select_float(0, pic)
    assert getattr(canvas_object_commands, command)(view)

    poly = pic.float_pr.wrap_polygon
    assert poly is not None and len(poly) > 5
    fb = float_edit.box_for_item(view.pagination.pages[0], pic)
    assert fb.polygon is not None
    # Near the bottom only the right edge of the triangle is opaque, so text may come
    # far closer from the left than with square wrapping.
    segs = calculate_line_segments(72.0, 540.0, fb.y + fb.h - 14.0, 12.0, [fb])
    assert segs[0][1] > fb.x + 90.0


def test_through_lets_text_into_a_concave_area() -> None:
    # A "U": two prongs 0..30 and 70..100 with an open gap between them at the top.
    u = [(0, 0), (30, 0), (30, 70), (70, 70), (70, 0), (100, 0), (100, 100), (0, 100), (0, 0)]
    poly = [(100.0 + x * 2, 100.0 + y) for x, y in u]

    def box(mode: WrapMode) -> FloatBox:
        return FloatBox(
            x=100.0,
            y=100.0,
            w=200.0,
            h=100.0,
            wrap_mode=mode,
            side=WrapSide.BOTH,
            dist=WrapDist(0.0, 0.0, 0.0, 0.0),
            polygon=poly,
        )

    band = (110.0, 12.0)  # inside the prongs
    through = calculate_line_segments(0.0, 500.0, *band, [box(WrapMode.THROUGH)])
    tight = calculate_line_segments(0.0, 500.0, *band, [box(WrapMode.TIGHT)])
    assert any(160.0 <= a and b <= 240.0 for a, b in through)
    assert not any(160.0 <= a and b <= 240.0 for a, b in tight)


# ------------------------------------------------------- Q8 inline -> floating keeps position


def test_inline_to_floating_keeps_the_visual_position(qapp) -> None:
    pic = PictureItem(
        name="p.png",
        width=60.0,
        height=40.0,
        raw_data={"bytes": _red_png(60, 40), "ext": "png"},
        image_part="media/p.png",
    )
    doc = Document()
    doc.main.blocks = [
        Paragraph(runs=[TextItem(TEXT)]),
        Paragraph(runs=[TextItem("Before the picture "), pic, TextItem(" after it.")]),
    ]
    view = _canvas(doc)
    page = view.pagination.pages[0]
    before = float_edit.box_for_item(page, pic, view._line_geometry)
    view.select_float(0, pic)
    assert canvas_object_commands.wrap_front(view)
    after = float_edit.box_for_item(view.pagination.pages[0], pic, view._line_geometry)
    assert pic.float_pr is not None
    assert after.x == pytest.approx(before.x, abs=1.0)
    assert after.y == pytest.approx(before.y, abs=1.0)
    assert view.history.can_undo()


# ------------------------------------------------ Q11 rotation, effectExtent, inside/outside


def _float(width: float, height: float, **kw) -> PictureItem:
    return PictureItem(
        name="r.png",
        width=width,
        height=height,
        raw_data={"bytes": _red_png(10, 10), "ext": "png"},
        image_part="media/r.png",
        float_pr=FloatProperties(
            wrap=WrapMode.SQUARE,
            pos_h=PositionH(rel="page", offset=200.0),
            pos_v=PositionV(rel="page", offset=300.0),
            dist=WrapDist(0.0, 0.0, 0.0, 0.0),
            **kw,
        ),
    )


def _resolve(item, odd_page: bool = True) -> FloatBox:
    return resolve_float_box(
        item,
        page_dims=(612.0, 792.0),
        margin_dims=(90.0, 90.0, 72.0, 72.0),
        col_dims=(90.0, 432.0),
        para_top=72.0,
        odd_page=odd_page,
    )


def test_rotated_float_wraps_its_rotated_bounds() -> None:
    item = _float(200.0, 50.0)
    item.rotation = 90.0
    fb = _resolve(item)
    # Turned upright, the object spans x 275..325 and y 225..375.
    above = calculate_line_segments(0.0, 600.0, 240.0, 12.0, [fb])
    assert any(a <= 100.0 for a, _b in above)
    assert not any(a < 320.0 < b for a, b in above)
    beside = calculate_line_segments(0.0, 600.0, 320.0, 12.0, [fb])
    assert any(a <= 210.0 < b and b <= 276.0 for a, b in beside)


def test_effect_extent_widens_the_wrap_box_and_round_trips(qapp, tmp_path) -> None:
    from atboffice.modules.writer.io.docx_reader import read_docx
    from atboffice.modules.writer.io.docx_writer import write_docx

    item = _float(100.0, 50.0, effect_extent=WrapDist(top=5.0, bottom=5.0, left=20.0, right=30.0))
    fb = _resolve(item)
    segs = calculate_line_segments(0.0, 600.0, 310.0, 12.0, [fb])
    assert max(b for a, b in segs if a < 200.0) <= 180.0 + 0.01
    assert min(a for a, b in segs if a > 200.0) >= 330.0 - 0.01

    doc = Document()
    doc.main.blocks = [Paragraph(runs=[item, TextItem("x")])]
    path = tmp_path / "eff.docx"
    write_docx(doc, path)
    back = read_docx(path)
    pic = next(r for r in back.main.blocks[0].runs if isinstance(r, PictureItem))
    eff = pic.float_pr.effect_extent
    assert (eff.left, eff.top, eff.right, eff.bottom) == pytest.approx((20.0, 5.0, 30.0, 5.0))


@pytest.mark.parametrize(
    ("align", "odd", "expected"),
    [
        ("inside", True, 90.0),
        ("inside", False, 422.0),
        ("outside", True, 422.0),
        ("outside", False, 90.0),
    ],
)
def test_inside_outside_alignment_follows_page_parity(align, odd, expected) -> None:
    item = _float(100.0, 50.0)
    item.float_pr.pos_h = PositionH(rel="margin", align=align)
    assert _resolve(item, odd_page=odd).x == pytest.approx(expected)


def test_outside_float_on_an_even_page_sits_on_the_left(qapp) -> None:
    item = _float(100.0, 50.0)
    item.float_pr.pos_h = PositionH(rel="margin", align="outside")
    item.float_pr.pos_v = PositionV(rel="paragraph", offset=0.0)
    doc = Document()
    doc.main.blocks = [
        Paragraph(runs=[TextItem("Page one"), BreakItem("page")]),
        Paragraph(runs=[item, TextItem("Page two")]),
    ]
    view = _canvas(doc)
    page2 = view.pagination.pages[1]
    fb = next(b for b in page2.float_boxes if b.item is item)
    assert fb.x == pytest.approx(doc.sect.ml, abs=0.5)


def test_rotated_inline_picture_takes_its_rotated_size(qapp) -> None:
    from atboffice.modules.writer.layout.portions import PortionType, layout_paragraph

    pic = PictureItem(name="i.png", width=100.0, height=20.0, rotation=90.0)
    lay = layout_paragraph(Paragraph(runs=[pic]), 400.0)
    po = next(p for line in lay.lines for p in line.portions if p.type is PortionType.GRAPHIC)
    assert po.width == pytest.approx(20.0, abs=0.01)
    assert po.ascent == pytest.approx(100.0, abs=0.01)


# ------------------------------------------------------------ Q12 exact line spacing


def test_exact_spacing_clips_a_tall_inline_picture(qapp) -> None:
    from atboffice.modules.writer.layout.portions import layout_paragraph

    pic = PictureItem(
        name="tall.png",
        width=50.0,
        height=120.0,
        raw_data={"bytes": _red_png(50, 120), "ext": "png"},
        image_part="media/tall.png",
    )
    para = Paragraph(runs=[TextItem("Text "), pic, TextItem(" more text")])
    para.p_pr.sp.line_rule = "exact"
    para.p_pr.sp.line = 14.0
    lay = layout_paragraph(para, 400.0)
    line = lay.lines[0]
    assert line.height == pytest.approx(14.0)
    assert 0.0 < line.baseline - line.top <= 14.0
    assert line.clip_graphics is True

    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem(TEXT)]), para]
    view = _canvas(doc)
    page = view.pagination.pages[0]
    col = page.regions[0].columns[0]
    frag = next(f for f in col.fragments if f.paragraph is para)
    ln = frag.lines[0]
    top_pt = page.body_top + col.top + frag.top + ln.top
    w_px = round(view.pt_to_px(page.width))
    h_px = round(view.pt_to_px(page.height))
    img = QImage(w_px, h_px, QImage.Format.Format_ARGB32)
    img.fill(QColor("white"))
    painter = QPainter(img)
    try:
        view._paint_page_content(painter, QRectF(0, 0, w_px, h_px), page)
    finally:
        painter.end()
    blue_rows = [
        y
        for y in range(h_px)
        for x in range(0, w_px, 2)
        if (c := img.pixelColor(x, y)).blue() > 200 and c.green() < 60 and c.red() < 60
    ]
    assert blue_rows
    assert min(blue_rows) >= view.pt_to_px(top_pt) - 1.5
    assert max(blue_rows) <= view.pt_to_px(top_pt + 14.0) + 1.5
