# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""What a shape looks like on the canvas, before and while its text is edited."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QImage, QPainter

from atboffice.modules.presentation.models.presentation import Presentation, Slide
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.views.slide_canvas import SlideScene

SCALE = 2.0


def scene_of(pres: Presentation) -> SlideScene:
    return SlideScene(slide=pres.slides[0], presentation=pres)


def scene_with(*shapes: Shape) -> SlideScene:
    pres = Presentation()
    pres.slides = [Slide(id="s1", shapes=list(shapes))]
    return scene_of(pres)


def picture(scene: SlideScene, shape: Shape, room: float = 30.0) -> QImage:
    """The canvas round ``shape``, ``room`` points wider at each side."""
    box = QRectF(shape.x, shape.y, shape.w, shape.h).adjusted(-room, -room, room, room)
    image = QImage(
        round(box.width() * SCALE), round(box.height() * SCALE), QImage.Format.Format_RGB32
    )
    image.fill(Qt.GlobalColor.white)
    painter = QPainter(image)
    scene.render(painter, QRectF(image.rect()), box)
    painter.end()
    return image


def ink(image: QImage, darker_than: int = 110) -> set[tuple[int, int]]:
    """The dark places of ``image``, in squares of 2 x 2 pixels."""
    return {
        (x // 2, y // 2)
        for y in range(image.height())
        for x in range(image.width())
        if image.pixelColor(x, y).lightness() < darker_than
    }


def likeness(one: set[Any], other: set[Any]) -> float:
    """How much of the ink two pictures share, 0 to 1."""
    return len(one & other) / max(1, len(one | other))


def extent(places: set[tuple[int, int]]) -> tuple[int, int, int, int]:
    xs, ys = [x for x, _y in places], [y for _x, y in places]
    return min(xs), min(ys), max(xs), max(ys)
