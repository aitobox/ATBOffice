# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Cast, double and embossed shadows of VML shapes and WordArt (#1325)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.models.document import Document
from atboffice.modules.writer.models.drawing import ShapeItem
from atboffice.modules.writer.views.shape_painter import _cast_transform, paint_shape
from tests.modules.writer._word_r18 import docx, saved_part, shapes

TEXT = '<v:textpath style="font-family:&quot;Arial&quot;" trim="t" fitpath="t" string="HHH"/>'
CAST = (
    '<v:shadow on="t" type="perspective" color="red" origin=",.5" offset="0,0" matrix="{matrix}"/>'
)


def _doc(tmp_path: Path, inside: str, attrs: str = "", text: str = "") -> Document:
    shape = (
        f'<w:p><w:r><w:pict><v:shape id="s" {attrs} style="position:absolute;margin-left:0;'
        f'margin-top:0;width:200pt;height:40pt;z-index:1">{inside}{text}</v:shape></w:pict></w:r></w:p>'
    )
    return read_docx(docx(tmp_path / "shadow.docx", shape))


def _shape(tmp_path: Path, inside: str, attrs: str = "", text: str = "") -> ShapeItem:
    return shapes(_doc(tmp_path, inside, attrs, text))[0]


def _box(shape: ShapeItem, name: str) -> tuple[int, int, int, int] | None:
    """What is of colour ``name`` when ``shape`` is painted with its corner at (200, 100)."""
    image = QImage(600, 300, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    paint_shape(painter, shape, QRectF(200, 100, shape.width, shape.height), 1.0)
    painter.end()
    color = QColor(name)
    spots = [(x, y) for y in range(300) for x in range(600) if image.pixelColor(x, y) == color]
    if not spots:
        return None
    xs, ys = [p[0] for p in spots], [p[1] for p in spots]
    return min(xs), min(ys), max(xs), max(ys)


def test_the_matrix_is_read_with_its_defaults(tmp_path: Path) -> None:
    spec = _shape(tmp_path, CAST.format(matrix=",-56756f,,.5,,-95367431641e-17")).raw_data["shadow"]
    assert spec["matrix"] == pytest.approx((1.0, -0.866, 0.0, 0.5, 0.0, -9.5367e-7), abs=1e-3)
    assert spec["matrix"][5] == pytest.approx(-9.5367e-7, rel=1e-3)
    assert spec["origin"] == (0.0, 0.5)
    broken = _shape(tmp_path, CAST.format(matrix="x,nan,,2")).raw_data["shadow"]
    assert broken["matrix"] == (1.0, 0.0, 0.0, 2.0, 0.0, 0.0)


@pytest.mark.parametrize(
    "shadow",
    [
        '<v:shadow on="t" color="red" offset="6pt,-6pt"/>',
        '<v:shadow on="t" type="perspective" color="red" offset="6pt,-6pt" offset2="-3pt"/>',
        '<v:shadow on="t" color="red" offset="6pt,-6pt" matrix="2,,,2"/>',
        '<v:shadow on="t" type="double" color="red" offset="6pt,-6pt"/>',
    ],
)
def test_plain_shadows_stay_as_they_were(qapp: Any, tmp_path: Path, shadow: str) -> None:
    shape = _shape(tmp_path, shadow)
    assert set(shape.raw_data["shadow"]) == {"color", "alpha", "blur", "dist", "angle"}
    left, top, right, _bottom = _box(shape, "red") or (0, 0, 0, 0)
    assert (left, top, right) == (206, 94, 405)


def test_a_cast_shadow_leans_from_the_foot_of_the_shape(qapp: Any, tmp_path: Path) -> None:
    # Half as high and leaning right by 0.866 of the height, as in row 4 of the issue.
    attrs = 'filled="t" stroked="f"'
    right = _box(_shape(tmp_path, CAST.format(matrix=",-56756f,,.5"), attrs), "red")
    assert right is not None and right[2] == pytest.approx(400 + 0.866 * 40, abs=4)
    # Turned over below the foot and leaning left, as in row 7.
    under = _box(_shape(tmp_path, CAST.format(matrix=",56756f,,-.5"), attrs), "red")
    assert under is not None
    assert under[0] == pytest.approx(200 - 0.866 * 40, abs=2)
    assert (under[1], under[3]) == (pytest.approx(140, abs=1), pytest.approx(160, abs=1))


def test_word_art_casts_one_too(qapp: Any, tmp_path: Path) -> None:
    attrs = 'type="#_x0000_t136"'
    under = _box(_shape(tmp_path, CAST.format(matrix=",56756f,,-.5"), attrs, TEXT), "red")
    assert under is not None and under[0] < 180 and under[3] > 155


def test_perspective_is_counted_in_emu_whatever_the_zoom() -> None:
    spec = {"matrix": (1.0, 0.0, 0.0, 1.0, 0.0, -1 / 508000), "origin": (0.0, 0.5)}
    for scale in (1.0, 2.5):
        box = QRectF(0, 0, 200 * scale, 40 * scale)
        turn = _cast_transform(spec, box, scale)
        # 40 points above the foot everything is half as large.
        corner = turn.map(QPointF(0.0, 0.0))
        assert (corner.x(), corner.y()) == pytest.approx((50 * scale, 20 * scale))
        foot = turn.map(box.bottomLeft())
        assert (foot.x(), foot.y()) == pytest.approx((0.0, 40 * scale))


def test_a_double_shadow_has_two(qapp: Any, tmp_path: Path) -> None:
    shadow = (
        '<v:shadow on="t" type="double" color="#868686" color2="shadow add(102)" '
        'offset="-3pt,-3pt" offset2="-6pt,-6pt"/>'
    )
    shape = _shape(tmp_path, shadow, 'stroked="f"')
    near, far = _box(shape, "#868686"), _box(shape, "#ECECEC")
    assert near is not None and near[:2] == (197, 97)
    assert far is not None and far[:2] == (194, 94)


def test_embossed_word_art_is_no_picture(qapp: Any, tmp_path: Path) -> None:
    shadow = (
        '<v:imagedata embosscolor="shadow add(51)"/><v:shadow on="t" type="emboss" '
        'color="lineOrFill darken(153)" color2="shadow add(20)" offset="1pt,1pt"/>'
    )
    shape = _shape(tmp_path, shadow, 'type="#_x0000_t136" stroked="f"', TEXT)
    spec = shape.raw_data["shadow"]
    assert spec["color"] == "#999999"
    assert spec["second"] == {"color": "#ADADAD", "offset": (-1.0, -1.0)}
    assert _box(shape, "#999999") and _box(shape, "#ADADAD")
    outlined = _shape(tmp_path, shadow, 'type="#_x0000_t136" strokecolor="red"', TEXT)
    assert outlined.raw_data["shadow"]["color"] == "#990000"


def test_a_named_picture_is_still_one(tmp_path: Path) -> None:
    assert not shapes(_doc(tmp_path, '<v:imagedata r:id="rId99"/>', text=TEXT))
    assert not shapes(_doc(tmp_path, '<v:imagedata embosscolor="red"/>'))


def test_the_shadow_is_saved_as_it_was(tmp_path: Path) -> None:
    saved = saved_part(_doc(tmp_path, CAST.format(matrix=",56756f,,.5")), "word/document.xml")
    assert b'matrix=",56756f,,.5"' in saved and b'origin=",.5"' in saved
