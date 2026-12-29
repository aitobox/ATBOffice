# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Text and tables stay inside triangles, ellipses and diamonds (#1267)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from atboffice.drawing.preset_geometries.text_rect import inscribed_text_rect, preset_text_rect
from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.layout.shape_text import (
    OWN_TEXT_FRAME_KEY,
    fitted_height,
    invalidate_shape_text,
    layout_shape_text,
    text_clip,
)
from tests.modules.writer._word_r18 import docx, paragraph, saved_part, shape_xml, shapes

CENTERED = '<w:p><w:pPr><w:jc w:val="center"/></w:pPr><w:r><w:t>{}</w:t></w:r></w:p>'
CELL = f'<w:tc><w:tcPr><w:tcW w:w="882" w:type="dxa"/></w:tcPr>{paragraph("A")}</w:tc>'
TABLE = (
    '<w:tbl><w:tblPr><w:tblW w:w="0" w:type="auto"/></w:tblPr><w:tblGrid><w:gridCol w:w="882"/>'
    f'<w:gridCol w:w="882"/></w:tblGrid>{f"<w:tr>{CELL * 2}</w:tr>" * 2}</w:tbl>'
)
TEXT = CENTERED.format("This is a triangle having a table inside:") + TABLE + CENTERED.format("")
W, H = 206.73, 216.0


def _doc(tmp_path: Path, geometry: str, text: str = TEXT) -> Any:
    body_pr = '<wps:bodyPr anchor="ctr"/>'
    xml = shape_xml(text, geometry=geometry, size=(W, H), body_pr=body_pr)
    return read_docx(docx(tmp_path / f"{geometry}.docx", xml))


def _half_width(geometry: str, y: float) -> float:
    """Half the width of the shape ``y`` points down."""
    if geometry == "triangle":
        return W / 2.0 * y / H
    if geometry == "diamond":
        return W / 2.0 * (1.0 - abs(2.0 * y / H - 1.0))
    return float(W / 2.0 * (1.0 - (2.0 * y / H - 1.0) ** 2) ** 0.5)


@pytest.mark.parametrize("geometry", ["triangle", "ellipse", "diamond"])
def test_text_and_table_stay_inside_the_outline(qapp: Any, tmp_path: Path, geometry: str) -> None:
    doc = _doc(tmp_path, geometry)
    (shape,) = shapes(doc)
    blocks = [b for b in layout_shape_text(shape, doc) if b.kind == "table" or b.layout.width > 0]
    assert sum(b.kind == "line" for b in blocks) >= 2  # the caption is broken up
    assert sum(b.kind == "table" for b in blocks) == 1
    for block in blocks:
        for y in (block.y, block.y + block.layout.height):
            assert block.x >= W / 2.0 - _half_width(geometry, y) - 0.1
            assert block.x + block.layout.width <= W / 2.0 + _half_width(geometry, y) + 0.1
    table = next(b for b in blocks if b.kind == "table")
    if geometry == "triangle":  # there the table is as wide as the frame
        assert table.x + table.layout.width / 2.0 == pytest.approx(W / 2.0, abs=6.0)


@pytest.mark.parametrize("geometry", ["rect", "roundRect"])
def test_boxes_keep_the_whole_width(qapp: Any, tmp_path: Path, geometry: str) -> None:
    doc = _doc(tmp_path, geometry)
    (shape,) = shapes(doc)
    table = next(b for b in layout_shape_text(shape, doc) if b.kind == "table")
    assert table.x == pytest.approx(7.2)
    assert sum(b.kind == "line" for b in layout_shape_text(shape, doc)) == 2


def test_the_frame_follows_the_apex_and_a_mirrored_shape() -> None:
    assert inscribed_text_rect("triangle") == pytest.approx((0.25, 0.5, 0.75, 1.0))
    assert inscribed_text_rect("triangle", {"adj": 0.0}) == pytest.approx((0.0, 0.5, 0.5, 1.0))
    assert inscribed_text_rect("triangle", flip_v=True) == pytest.approx((0.25, 0.0, 0.75, 0.5))
    assert inscribed_text_rect("rect") == (0.0, 0.0, 1.0, 1.0)


def test_slides_keep_their_frames() -> None:
    for geometry in ("triangle", "ellipse", "diamond"):
        frame = preset_text_rect(geometry, 100.0, 50.0)
        assert (frame.x(), frame.y(), frame.width(), frame.height()) == (0.0, 0.0, 100.0, 50.0)


def test_diagram_shapes_bring_their_own_frame(qapp: Any, tmp_path: Path) -> None:
    doc = _doc(tmp_path, "ellipse")
    (shape,) = shapes(doc)
    shape.raw_data[OWN_TEXT_FRAME_KEY] = True
    invalidate_shape_text(shape)
    table = next(b for b in layout_shape_text(shape, doc) if b.kind == "table")
    assert table.x == pytest.approx(7.2)


def test_an_ellipse_that_fits_its_text_holds_all_of_it(qapp: Any, tmp_path: Path) -> None:
    doc = _doc(tmp_path, "ellipse", paragraph("one two three four five six seven") * 6)
    (shape,) = shapes(doc)
    shape.autofit = "shape"
    shape.height = fitted_height(shape, doc)
    last = layout_shape_text(shape, doc)[-1]
    frame_bottom = shape.height * inscribed_text_rect("ellipse")[3]
    assert last.y + last.layout.height == pytest.approx(frame_bottom - 3.6, abs=0.5)


def test_the_shape_survives_saving(qapp: Any, tmp_path: Path) -> None:
    saved = saved_part(_doc(tmp_path, "triangle"), "word/document.xml")
    assert b'prst="triangle"' in saved
    assert saved.count(b"<w:tbl>") == 1


@pytest.mark.parametrize("geometry", ["ellipse", "diamond", "triangle"])
@pytest.mark.parametrize("size", [24.0, 28.0, 36.0])
def test_a_number_in_a_small_shape_is_not_hidden(
    qapp: Any, tmp_path: Path, geometry: str, size: float
) -> None:
    text = CENTERED.format("1")
    xml = shape_xml(
        text, geometry=geometry, size=(size, size), body_pr='<wps:bodyPr anchor="ctr"/>'
    )
    doc = read_docx(docx(tmp_path / "small.docx", xml))
    (shape,) = shapes(doc)
    (block,) = layout_shape_text(shape, doc)
    x, _y, w, _h = text_clip(shape, [block])
    assert x <= block.x + 0.01 and block.x + block.layout.width <= x + w + 0.01
    assert block.x + block.layout.width / 2.0 == pytest.approx(size / 2.0, abs=0.5)


def test_text_that_only_fits_the_whole_box_uses_it(qapp: Any, tmp_path: Path) -> None:
    doc = _doc(tmp_path, "ellipse", paragraph("one two three four") * 11)
    (shape,) = shapes(doc)
    first = layout_shape_text(shape, doc)[0]
    assert first.x == pytest.approx(7.2)
    shape.height *= 2.0  # with room enough it goes back inside
    assert layout_shape_text(shape, doc)[0].x > 30.0
