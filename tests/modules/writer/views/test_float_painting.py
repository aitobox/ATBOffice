# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Painting of rotated and mirrored floating pictures (#833, #837)."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.models.document import Document, Paragraph, TextItem, reindex
from atboffice.modules.writer.models.drawing import (
    FloatProperties,
    PictureItem,
    PositionH,
    PositionV,
    WrapMode,
)
from atboffice.modules.writer.views.wrap_outline import auto_wrap_polygon

CRAFT = Path(__file__).parents[3] / "docs" / "word" / "craft"
FLIPPED = CRAFT / "libreoffice__d862f635240c__tdf95970.docx"
RED, GREEN, BLUE, YELLOW = "#ff0000", "#00ff00", "#0000ff", "#ffff00"


def _quadrants() -> bytes:
    """Red | green over blue | yellow."""
    image = QImage(40, 40, QImage.Format.Format_ARGB32)
    painter = QPainter(image)
    for x, y, color in ((0, 0, RED), (20, 0, GREEN), (0, 20, BLUE), (20, 20, YELLOW)):
        painter.fillRect(x, y, 20, 20, QColor(color))
    painter.end()
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buf, "PNG")
    return bytes(buf.data().data())


def _view(rotation: float = 0.0, flip_h: bool = False, flip_v: bool = False):
    from atboffice.modules.writer.views.canvas_view import WriterCanvasView

    pic = PictureItem(
        name="q.png",
        width=100.0,
        height=100.0,
        rotation=rotation,
        flip_h=flip_h,
        flip_v=flip_v,
        raw_data={"bytes": _quadrants(), "ext": "png"},
        image_part="media/q.png",
        float_pr=FloatProperties(
            wrap=WrapMode.SQUARE,
            pos_h=PositionH(rel="page", offset=250.0),
            pos_v=PositionV(rel="page", offset=250.0),
        ),
    )
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem("Anchor"), pic])]
    reindex(doc)
    view = WriterCanvasView()
    view.resize(1000, 900)
    view.set_document(doc)
    return view, pic


def _render(view) -> QImage:
    image = QImage(view.viewport().size(), QImage.Format.Format_ARGB32)
    image.fill(QColor("white"))
    view.viewport().render(image)
    return image


def _at(view, image: QImage, x_pt: float, y_pt: float) -> str:
    rect = view.page_rect_canvas(0)
    x = rect.left() - view.horizontalScrollBar().value() + view.pt_to_px(x_pt)
    y = rect.top() - view.verticalScrollBar().value() + view.pt_to_px(y_pt)
    return image.pixelColor(int(x), int(y)).name()


@pytest.mark.parametrize("rotation", [0.0, 30.0, 45.0, 180.0])
def test_a_floating_picture_paints_once(qapp, rotation: float) -> None:
    view, pic = _view(rotation)
    calls: list[object] = []
    paint = view._paint_picture

    def counted(painter, item, rect, *args, **kw):
        if rect.width() > 0 and rect.height() > 0:
            calls.append(item)
        return paint(painter, item, rect, *args, **kw)

    view._paint_picture = counted
    image = _render(view)
    assert calls == [pic]
    # Nothing of it at the anchor paragraph, in the page's top left corner.
    colors = {_at(view, image, 72.0 + dx, 72.0 + dy) for dx in range(0, 60, 6) for dy in (25, 40)}
    assert colors.isdisjoint({RED, GREEN, BLUE, YELLOW})


@pytest.mark.parametrize(
    ("rotation", "flip_h", "flip_v", "expected"),
    [
        (0.0, False, False, [RED, GREEN, BLUE, YELLOW]),
        (0.0, True, False, [GREEN, RED, YELLOW, BLUE]),
        (0.0, False, True, [BLUE, YELLOW, RED, GREEN]),
        (90.0, False, False, [BLUE, RED, YELLOW, GREEN]),
        # Mirrored first, then turned clockwise.
        (90.0, True, False, [YELLOW, GREEN, BLUE, RED]),
    ],
)
def test_flips_are_drawn(qapp, rotation, flip_h, flip_v, expected) -> None:
    view, _pic = _view(rotation, flip_h, flip_v)
    image = _render(view)
    got = [_at(view, image, x, y) for y in (275.0, 325.0) for x in (275.0, 325.0)]
    assert got == expected


def test_a_flip_is_read_and_written(tmp_path) -> None:
    doc = read_docx(FLIPPED)
    pic = next(r for r in doc.main.blocks[0].runs if isinstance(r, PictureItem))
    assert pic.flip_h and not pic.flip_v
    pic.raw_xml = None  # an edited picture is written from the model
    write_docx(doc, tmp_path / "flip.docx")
    saved = read_docx(tmp_path / "flip.docx")
    again = next(r for r in saved.main.blocks[0].runs if isinstance(r, PictureItem))
    assert again.flip_h and not again.flip_v
    assert again.rotation == pytest.approx(pic.rotation, abs=0.1)


def test_the_wrap_outline_follows_a_flip(qapp) -> None:
    view, pic = _view()
    image = QImage(40, 40, QImage.Format.Format_ARGB32)
    image.fill(QColor(0, 0, 0, 0))
    painter = QPainter(image)
    painter.fillRect(0, 0, 10, 40, QColor("black"))  # opaque at the left only
    painter.end()
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buf, "PNG")
    pic.raw_data = {"bytes": bytes(buf.data().data()), "ext": "png"}
    pic.image_part = "media/left.png"
    assert max(x for x, _y in auto_wrap_polygon(view, pic)) < 0.5
    pic.flip_h = True
    assert min(x for x, _y in auto_wrap_polygon(view, pic)) > 0.5
