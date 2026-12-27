# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Glows, slanted shadows and reflections of letters, as Word 2010 draws them (#1136)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath

from atboffice.drawing.text_painter import paint_outer_effects, paint_text_path
from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.models import text_effects as fx
from atboffice.modules.writer.models.document import Paragraph
from atboffice.modules.writer.views.canvas_view import WriterCanvasView

CRAFT = Path(__file__).parents[3] / "docs/word/craft"
FIXTURE = CRAFT / "libreoffice__323bc4a8fe0e__TextEffects_Glow_Shadow_Reflection.docx"
ZOOM = 4.0


def _effects() -> list[tuple[str, dict[str, Any]]]:
    doc = read_docx(FIXTURE)
    para = next(b for b in doc.main.blocks if isinstance(b, Paragraph) and b.runs)
    runs = [r for r in para.runs if getattr(r, "text", "").strip()]
    return [(r.text.strip(), fx.text_effects(r.r_pr.w14, doc.theme_colors)) for r in runs]


def test_the_effects_of_the_file() -> None:
    found = _effects()
    assert [t for t, _e in found] == ["Libre", "Office"] * 3
    slanted, soft = found[2][1]["shadow"], found[3][1]["shadow"]
    assert {k: slanted[k] for k in ("sx", "sy", "ky", "algn")} == {
        "sx": 1.0,
        "sy": -0.3,
        "ky": 0.0,
        "algn": "bl",
    }
    assert slanted["kx"] == pytest.approx(-13.34)
    assert not {"sx", "sy", "kx", "ky", "algn"} & set(soft)
    assert found[4][1]["reflection"] == pytest.approx(
        {
            "start": 0.6,
            "size": 0.6,
            "dist": 4.725,
            "end": 0.009,
            "begin": 0,
            "blur": 0.5,
            "scale": 1,
        },
        abs=0.001,
    )


def _image(draw: Callable[[QPainter], None]) -> QImage:
    image = QImage(120, 120, QImage.Format.Format_ARGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    draw(painter)
    painter.end()
    return image


def _box() -> QPainterPath:
    path = QPainterPath()
    path.addRect(40, 30, 40, 20)
    return path


def _marks(image: QImage) -> QRectF:
    """The bounds of what is painted."""
    marked = [
        (x, y)
        for x in range(image.width())
        for y in range(image.height())
        if image.pixelColor(x, y).lightness() < 200
    ]
    xs, ys = zip(*marked, strict=True)
    return QRectF(min(xs), min(ys), max(xs) + 1 - min(xs), max(ys) + 1 - min(ys))


class _Thing:
    def __init__(self, **shadow: Any) -> None:
        self.shadow = {"color": "#000000", "alpha": 1.0, "blur": 0.0, "dist": 0.0, **shadow}


def test_a_shadow_is_stretched_about_its_anchor(qapp: Any) -> None:
    room = QRectF(40, 20, 40, 40)  # ten below the shape

    def bounds(**shadow: Any) -> QRectF:
        return _marks(_image(lambda p: paint_outer_effects(p, _Thing(**shadow), _box(), box=room)))

    assert bounds() == QRectF(40, 30, 40, 20)
    assert bounds(sy=-0.5, algn="bl") == QRectF(40, 65, 40, 10)
    assert bounds(sx=0.5, algn="tr") == QRectF(60, 30, 20, 20)
    assert bounds(sx=0.5, sy=0.5, algn="ctr") == QRectF(50, 35, 20, 10)
    slanted = bounds(sy=-1.0, kx=-45.0, algn="bl")
    assert slanted.top() == 70 and slanted.bottom() == 90
    assert slanted.left() == pytest.approx(50, abs=1.1)  # ten above the anchor
    assert slanted.right() == pytest.approx(110, abs=1.1)


def test_a_glow_ends_at_its_radius(qapp: Any) -> None:
    glow = {"rad": 16.0, "color": "#0000FF", "alpha": 1.0}
    image = _image(lambda p: paint_text_path(p, _box(), {"glow": glow}, "#000000"))

    def strength(distance: int) -> float:
        return 1.0 - image.pixelColor(60, 50 + distance).redF()

    assert strength(1) > 0.9
    assert strength(8) == pytest.approx(0.5, abs=0.2)
    assert strength(18) < 0.05


def test_a_reflection_honours_its_opacities_and_its_room(qapp: Any) -> None:
    def shades(room: QRectF | None = None, **spec: float) -> list[float]:
        spec = {"start": 0.8, "size": 1.0, "dist": 0.0, **spec}
        image = _image(
            lambda p: paint_text_path(p, _box(), {"reflection": spec}, "#000000", 50.0, room)
        )
        return [1.0 - image.pixelColor(60, 50 + y).redF() for y in range(1, 30)]

    plain = shades()
    assert plain[0] == pytest.approx(0.76, abs=0.08) and plain[17] < 0.12 and plain[22] == 0
    assert shades(end=0.8)[17] == pytest.approx(0.8, abs=0.05)
    assert shades(begin=0.5)[8] == pytest.approx(0.8, abs=0.06)
    assert shades(size=0.5)[12] == 0
    # In a line twice as high the letters are seen farther down.
    assert shades(QRectF(40, 10, 40, 45))[17] > 0.4


def _paint_page(view: WriterCanvasView) -> tuple[QImage, dict[str, QRectF]]:
    """The page, and where its words stand; the zoom makes a point 5.33 pixels."""
    image = view.viewport().grab().toImage()
    page, rect = view.pagination.pages[0], view.page_rect_canvas(0)
    left = rect.left() - view.horizontalScrollBar().value()
    top = rect.top() - view.verticalScrollBar().value()
    column = page.regions[0].columns[0]
    frag = column.fragments[0]
    line = frag.lines[0]
    y = top + view.pt_to_px(page.body_top + column.top + frag.top + line.top)
    x = left + view.pt_to_px(page.body_left + column.left)
    words = {}
    for i, po in enumerate(line.portions):
        width = view.pt_to_px(po.width)
        words[f"{po.text.strip()}{i}"] = QRectF(x, y, width, view.pt_to_px(line.height))
        x += width
    return image, words


def test_the_page_looks_as_in_word(qtbot: Any) -> None:
    view = WriterCanvasView(read_docx(FIXTURE))
    qtbot.addWidget(view)
    view.resize(1600, 900)
    view.set_zoom(ZOOM)
    view.show()
    image, words = _paint_page(view)
    ratio = image.devicePixelRatio()
    boxes = [box for name, box in words.items() if name[:-1] in ("Libre", "Office")]
    assert len(boxes) == 6
    pt = view.pt_to_px(1.0)

    def pixels(box: QRectF, top: float, bottom: float) -> list[QColor]:
        """Pixels between two heights, in points from the bottom of the line."""
        return [
            image.pixelColor(int(x * ratio), int(y * ratio))
            for x in range(int(box.left()), int(box.right()), 2)
            for y in range(int(box.bottom() + top * pt), int(box.bottom() + bottom * pt), 2)
        ]

    blue, green, slanted, red, away, touching = boxes
    # Halos stay with the letters: nothing is left two lines away.
    for box, far in ((blue, 2.0), (green, 5.0)):
        assert any(c.saturation() > 40 for c in pixels(box, -4.0, -1.0))
        assert all(c.saturation() < 6 for c in pixels(box, far, far + 10.0))
    grey = pixels(slanted, 0.0, 4.5)
    assert min(c.lightness() for c in grey) < 235
    assert all(abs(c.red() - c.blue()) < 12 for c in grey)
    pink = [c for c in pixels(red, -3.0, 2.0) if c.red() > 240 and c.green() < 215]
    assert len(pink) > 50
    for box in (away, touching):
        assert min(c.lightness() for c in pixels(box, -1.0, 2.0)) < 215
