# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""VML shapes take what they leave out from their type; elbow connectors are lines (#1134)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.writer.io.docx_reader import _get_attr, read_docx
from atboffice.modules.writer.io.docx_shapes import parse_vml_shape
from atboffice.modules.writer.models.document import Paragraph
from atboffice.modules.writer.models.drawing import ShapeItem
from atboffice.modules.writer.views.shape_painter import paint_shape
from atboffice.vfs import etree as ET

CRAFT = Path(__file__).parents[3] / "docs/word/craft"
FIXTURE = CRAFT / "libreoffice__236afccd51d8__groupshape-child-rotation.docx"
NS = 'xmlns:v="urn:schemas-microsoft-com:vml" xmlns:o="urn:schemas-microsoft-com:office:office"'
ELBOW = (
    f'<v:shapetype {NS} id="_x0000_t34" coordsize="21600,21600" o:spt="34" o:oned="t" '
    'adj="10800" path="m,l@0,0@0,21600,21600,21600e" filled="f">'
    '<v:formulas><v:f eqn="val #0"/></v:formulas><v:path arrowok="t" fillok="f"/></v:shapetype>'
)


def _shape(shape: str, *types: str) -> ShapeItem:
    known = {(t := ET.fromstring(x)).get("id") or "": t for x in types}
    elem = ET.fromstring(shape.replace("<v:shape", f"<v:shape {NS}", 1))
    return parse_vml_shape(elem, 200.0, 100.0, lambda _e, _o: None, _get_attr, known)


def _cmds(item: ShapeItem) -> list[list[Any]]:
    assert item.custom_path is not None
    return item.custom_path["paths"][0]["cmds"]


def _painted(item: ShapeItem, w: int, h: int) -> QImage:
    image = QImage(w + 40, h + 40, QImage.Format.Format_ARGB32)
    image.fill(QColor("yellow"))
    painter = QPainter(image)
    paint_shape(painter, item, QRectF(20, 20, w, h), 1.0)
    painter.end()
    return image


def _dark(image: QImage, x: float, y: float) -> bool:
    return any(
        image.pixelColor(round(x) + dx, round(y) + dy).lightness() < 90
        for dx in (-1, 0, 1)
        for dy in (-1, 0, 1)
    )


def test_the_connector_of_the_file_is_an_open_line() -> None:
    paras = [b for b in read_docx(FIXTURE).main.blocks if isinstance(b, Paragraph)]
    (group,) = [r for p in paras for r in p.runs if isinstance(r, ShapeItem)]
    item = next(c.item for c in group.children if c.item.name == "_x0000_s1047")
    assert item.fill is not None and item.fill.kind == "none"
    assert _cmds(item) == [["M", 0, 0], ["L", 10800, 0], ["L", 10800, 21600], ["L", 21600, 21600]]
    assert item.line.head and item.line.tail
    assert (item.rotation, item.flip_h, item.flip_v) == (180.0, False, True)
    # Text boxes keep their own geometry.
    label = next(c.item for c in group.children if c.item.name == "_x0000_s1034")
    assert label.geometry == "rect" and label.fill.kind == "solid" and not label.line.visible


def test_the_connector_is_painted_as_steps(qapp: Any) -> None:
    item = _shape(
        '<v:shape type="#_x0000_t34" style="rotation:180;flip:y">'
        '<v:stroke startarrow="block" endarrow="block"/></v:shape>',
        ELBOW,
    )
    image = _painted(item, 200, 100)
    # From the lower left over the middle to the upper right, as in Word.
    for x, y in ((60, 120), (120, 70), (180, 20)):
        assert _dark(image, x, y)
    for x, y in ((60, 20), (180, 120), (20, 70), (220, 70)):
        assert not _dark(image, x, y)
    for x, y in ((70, 70), (170, 70)):
        assert image.pixelColor(x, y) == QColor("yellow")
    assert _dark(image, 24, 122) and _dark(image, 216, 18)  # arrow heads at both ends


def test_a_shape_overrules_its_type() -> None:
    item = _shape('<v:shape type="#_x0000_t34" adj="5400" strokecolor="red"/>', ELBOW)
    assert _cmds(item)[1] == ["L", 5400, 0]
    kind = f'<v:shapetype {NS} id="t" path="m,l,21600,21600,21600xe" filled="f" stroked="f"/>'
    plain = _shape('<v:shape type="#t"/>', kind)
    assert plain.fill.kind == "none" and not plain.line.visible
    own = _shape('<v:shape type="#t" filled="t" stroked="t"/>', kind)
    assert own.fill.kind == "solid" and own.line.visible
    assert _cmds(own)[-1] == ["Z"]


@pytest.mark.parametrize(
    ("code", "preset"), [(32, "line"), (33, "bentConnector2"), (34, "bentConnector3")]
)
def test_connectors_whose_type_is_missing(code: int, preset: str) -> None:
    item = _shape(f'<v:shape type="#_x0000_t{code}"/>')
    assert item.geometry == preset and item.fill.kind == "none" and item.adjustments == {}
    moved = _shape(f'<v:shape type="#_x0000_t{code}" adj="5400"/>')
    assert moved.adjustments == {"adj1": pytest.approx(25000.0)}


def test_formulas_build_on_each_other() -> None:
    kind = (
        f'<v:shapetype {NS} id="t" coordsize="100,200" adj="10,20" '
        'path="m@2,l@3@1r5,-10,,5c0,0,10,10,20,@4x"><v:formulas>'
        '<v:f eqn="val #0"/><v:f eqn="val #1"/><v:f eqn="sum @0 @1 5"/>'
        '<v:f eqn="prod @2 2 5"/><v:f eqn="if @3 height width"/></v:formulas></v:shapetype>'
    )
    assert _cmds(_shape('<v:shape type="#t" adj=",30"/>', kind)) == [
        ["M", 35.0, 0.0],
        ["L", 14.0, 30.0],
        ["L", 19.0, 20.0],
        ["L", 19.0, 25.0],
        ["C", 0.0, 0.0, 10.0, 10.0, 20.0, 200.0],
        ["Z"],
    ]


@pytest.mark.parametrize("extra", ["ar,,5,5,1,1,2,2", "l@9,0"])
def test_an_outline_that_is_not_understood_leaves_a_box(extra: str) -> None:
    kind = f'<v:shapetype {NS} id="t" path="m,l5,5{extra}e"/>'
    item = _shape('<v:shape type="#t"/>', kind)
    assert item.geometry == "rect" and item.custom_path is None and item.fill.kind == "solid"
