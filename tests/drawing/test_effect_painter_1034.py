# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1034: the reflections and glows kept as markup are painted."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath

from atboffice.drawing.effect_painter import (
    glow_of,
    paint_glow,
    paint_reflection,
    reflection_of,
)
from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.io.pptx_writer import write_pptx
from atboffice.modules.presentation.models.designs import build_design
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.shape import Fill, Shape
from atboffice.modules.presentation.models.slide import Slide
from atboffice.modules.presentation.models.text import Paragraph, TextBody, TextRun
from atboffice.modules.presentation.views.slide_renderer import slide_png

CRAFT = Path(__file__).parents[1] / "docs/powerpoint/craft"
SHAPES = CRAFT / "openxml-sdk__58d2a602d089__AutoShapes_3D_Bevel_Reflection.pptx"
TEXT = CRAFT / "openxml-sdk__4d9d00ccc894__Text_withEffects_200chars.pptx"
A = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
FULL = 'stA="50000" endA="300" endPos="95000" dist="101600" dir="5400000" sy="-100000"'


def _reflection(attrs: str) -> dict[str, str]:
    return {"reflection": f"<a:reflection {A} {attrs}/>"}


def _glow(rad: int = 63500) -> dict[str, str]:
    color = '<a:schemeClr val="accent6"><a:alpha val="60000"/></a:schemeClr>'
    return {"glow": f'<a:glow {A} rad="{rad}">{color}</a:glow>'}


def _image(size: int = 120) -> QImage:
    image = QImage(size, size, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.white)
    return image


def _slide(*shapes: Shape) -> QImage:
    design = build_design("default", 960.0, 540.0)
    slide = Slide(id="s", layout="blank", design_id=design.id, shapes=list(shapes))
    pres = Presentation(designs={design.id: design}, slides=[slide])
    return QImage.fromData(slide_png(pres, 0, 960)[0])


def _box(**values: object) -> Shape:
    fill = Fill(type="solid", color="#0000FF")
    return Shape(id="b", type="rect", x=100, y=100, w=100, h=80, fill=fill, **values)


def test_reflection_is_read_from_its_markup() -> None:
    spec = reflection_of(_reflection(FULL + ' rotWithShape="0"'))
    assert spec is not None
    assert (spec.start, spec.end, spec.end_at) == (0.5, 0.003, 0.95)
    assert (spec.dist, spec.height, spec.turns_with_shape) == (8.0, 1.0, False)


@pytest.mark.parametrize(
    "effects",
    [
        None,
        {},
        _glow(),
        _reflection('stA="0" sy="-100000"'),
        _reflection('sy="100000"'),  # not a mirror image
        _reflection('sy="-100000" dir="0" dist="12700"'),  # beside the object
        _reflection('sy="broken"'),
        {"reflection": "<not xml"},
    ],
)
def test_what_is_no_reflection_below_is_not_painted(effects: dict[str, str] | None) -> None:
    assert reflection_of(effects) is None


def test_reflection_is_upside_down_and_fades(qapp) -> None:
    image = _image()
    spec = reflection_of(_reflection('stA="100000" endPos="100000" dist="63500" sy="-100000"'))
    assert spec is None  # ``dir`` is 0: it would lie to the right
    spec = reflection_of(_reflection(FULL.replace("50000", "100000")))
    painter = QPainter(image)

    def draw(canvas: QPainter) -> None:
        canvas.fillRect(QRectF(20, 10, 60, 20), QColor("red"))
        canvas.fillRect(QRectF(20, 30, 60, 20), QColor("blue"))

    paint_reflection(painter, QRectF(20, 10, 60, 40), spec, draw)
    painter.end()
    assert image.pixelColor(50, 54) == QColor("white")  # the gap of 8 points
    near, far = image.pixelColor(50, 60), image.pixelColor(50, 90)
    assert near.blue() > 240 and near.red() < 80  # the bottom colour comes first
    assert far.red() > 240 and far.green() > 150  # then the top one, paler
    # It ends at 95% and leaves no line there.
    assert all(image.pixelColor(50, y).lightness() > 250 for y in range(96, 120))


def test_glow_surrounds_the_path_in_the_themes_colour(qapp) -> None:
    glow = glow_of(_glow(), lambda name: QColor("#FF0000" if name == "accent6" else "#000000"))
    assert glow is not None
    color, radius = glow
    assert (color.name(), round(color.alphaF(), 2), radius) == ("#ff0000", 0.6, 5.0)
    assert glow_of(_glow(0), lambda _n: QColor("red")) is None
    image = _image()
    path = QPainterPath()
    path.addRect(40, 40, 40, 40)
    painter = QPainter(image)
    paint_glow(painter, path, color, radius)
    painter.end()
    beside, away = image.pixelColor(37, 60), image.pixelColor(20, 60)
    assert beside.red() > 250 and beside.green() < 220
    assert away == QColor("white")


def test_shape_reflection_lies_below_the_shape(qapp) -> None:
    image = _slide(_box(effects=_reflection(FULL)))
    assert image.pixelColor(150, 184) == QColor("white")
    below = image.pixelColor(150, 195)
    assert below.blue() == 255 and 100 < below.red() < 200
    plain = _slide(_box())
    assert plain.pixelColor(150, 195) == QColor("white")
    assert plain.copy(0, 0, 960, 181) == image.copy(0, 0, 960, 181)


@pytest.mark.parametrize("turns", [True, False])
def test_reflection_of_a_turned_shape(qapp, turns: bool) -> None:
    """Turned by 90 degrees the box spans x 110-190, y 90-190; 8 points further on it repeats."""
    spec = FULL + f' rotWithShape="{int(turns)}"'
    image = _slide(_box(rot=90.0, effects=_reflection(spec)))
    below, left = image.pixelColor(150, 203), image.pixelColor(97, 140)
    assert (below == QColor("white")) == turns
    assert (left == QColor("white")) == (not turns)


def test_reflection_of_a_shape_in_a_group(qapp) -> None:
    kid = _box(effects=_reflection(FULL))
    group = Shape(id="g", type="group", x=100, y=100, w=100, h=80, kids=[kid])
    assert _slide(group).pixelColor(150, 195) != QColor("white")


def _words(effects: dict[str, str] | None, **body: object) -> Shape:
    runs = [TextRun(text="HHHH", size=40.0, color="#0000FF", effects=effects)]
    text = TextBody(paragraphs=[Paragraph(runs=runs)], insets=(0.0, 0.0, 0.0, 0.0), **body)
    return Shape(id="t", type="text", x=100, y=100, w=200, h=50, text=text, fill=Fill(type="none"))


def _ink(image: QImage, rows: range) -> int:
    white = QColor("white")
    return sum(image.pixelColor(x, y) != white for y in rows for x in range(80, 330, 2))


@pytest.mark.parametrize("body", [{}, {"cols": 2}, {"wrap": False}, {"vert": "vert"}])
def test_text_effects_add_ink_and_leave_the_letters(qapp, body: dict[str, object]) -> None:
    everywhere = range(60, 400)
    plain = _slide(_words(None, **body))
    for effects in (_glow(), _reflection(FULL)):
        assert _ink(_slide(_words(effects, **body)), everywhere) > _ink(plain, everywhere)


def test_text_is_mirrored_on_its_baseline(qapp) -> None:
    plain = _slide(_words(None))
    rows = [y for y in range(90, 180) if _ink(plain, range(y, y + 1))]
    image = _slide(_words(_reflection(FULL.replace("101600", "0"))))
    height = rows[-1] - rows[0]
    assert _ink(image, range(rows[-1] + 2, rows[-1] + height // 2))
    assert not _ink(image, range(rows[-1] + height + 4, 300))


@pytest.mark.parametrize("deck", [SHAPES, TEXT])
def test_painting_does_not_change_what_is_saved(qapp, deck: Path) -> None:
    pres = read_pptx(deck)
    before = [s.to_dict() for s in pres.slides[0].shapes]
    slide_png(pres, 0)
    assert [s.to_dict() for s in pres.slides[0].shapes] == before
    again = read_pptx(write_pptx(pres))
    assert [s.effects for s in again.slides[0].shapes] == [s.effects for s in pres.slides[0].shapes]
