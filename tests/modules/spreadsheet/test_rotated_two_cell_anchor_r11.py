# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Rotated objects anchored by two cells keep their size (#1113)."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QTransform

from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.floating_object import (
    AnchorType,
    FloatingObject,
    frame_is_swapped,
    object_sheet_rect,
    rotate_object,
    set_object_sheet_rect,
    unrotated_size,
)
from atboffice.modules.spreadsheet.models.sheet_model import SheetDataModel
from atboffice.modules.spreadsheet.views.object_layer import HandleType, SpreadsheetObjectLayer

FIXTURE = (
    Path(__file__).parents[2]
    / "docs/excel/craft/libreoffice__104a78f6ae91__testShapeRotationImport.xlsx"
)
RED = "#FF0000"


def _layer(qtbot, sheet: SheetDataModel) -> SpreadsheetObjectLayer:
    layer = SpreadsheetObjectLayer(model=sheet)
    qtbot.addWidget(layer)
    layer.resize(1000, 1000)
    return layer


def _on_screen(frame: QRect, rotation: float, dx: float, dy: float) -> QPoint:
    """A point given from the centre of ``frame`` in its own axes, on the screen."""
    at = QTransform().rotate(rotation).map(QPointF(dx, dy)) + QRectF(frame).center()
    return QPoint(round(at.x()), round(at.y()))


def _shape(rotation: float = 0.0, size: tuple[int, int] = (300, 40)) -> FloatingObject:
    obj = FloatingObject(id=1, kind="rect", fill_color=RED, line_visible=False)
    sheet = SheetDataModel()
    set_object_sheet_rect(obj, sheet.geometry, 300, 300, *size)
    if rotation:
        rotate_object(obj, sheet.geometry, rotation)
    return obj


def test_swap_rule_at_its_edges() -> None:
    swapped = [a for a in (0, 44.9, 45, 90, 134.9, 135, 224, 225, 314, 315) if frame_is_swapped(a)]
    assert swapped == [45, 90, 134.9, 225, 314]


def test_shapes_of_the_file_have_their_full_size(qtbot) -> None:
    sheet = read_xlsx(FIXTURE).sheets[0]
    layer = _layer(qtbot, sheet)
    shapes = {d.text.strip(): d for d in sheet.drawings}
    for angle in (44, 45, 46, 134, 135, 136, 224, 225, 226, 314, 315, 316):
        obj = shapes[f"jobbra {angle}"]
        frame = layer.object_frame(obj)
        assert frame.width() == pytest.approx(obj.xfrm_size[0], abs=6)
        assert frame.height() == pytest.approx(44, abs=2)


def test_shapes_of_the_file_are_painted_and_hit_along_their_length(qtbot) -> None:
    sheet = read_xlsx(FIXTURE).sheets[0]
    layer = _layer(qtbot, sheet)
    image = QImage(1000, 1000, QImage.Format.Format_ARGB32)
    image.fill(QColor("white"))
    layer.render(image)
    for angle in (44, 45, 46, 134, 135, 136):
        obj = next(d for d in sheet.drawings if d.text == f"jobbra {angle}")
        frame = layer.object_frame(obj)
        near_end = _on_screen(frame, angle, frame.width() / 2 - 40, 0)
        assert image.pixelColor(near_end) == QColor(obj.fill_color)
        assert layer.hit_test(near_end.x(), near_end.y()) == (obj, HandleType.BODY)
        beside = _on_screen(frame, angle, frame.width() / 2 - 40, 30)
        assert image.pixelColor(beside).lightness() > 230
        assert layer.hit_test(beside.x(), beside.y())[0] is not obj


def test_box_around_the_turned_object_is_still_understood() -> None:
    obj = FloatingObject(id=1, rotation=30.0, xfrm_size=(200.0, 100.0))
    assert unrotated_size(obj, 223, 187) == (200, 100)
    line = FloatingObject(id=1, rotation=30.0, xfrm_size=(200.0, 0.0))
    assert unrotated_size(line, 173, 100) == (200, 0)


def test_frame_kept_on_its_side_by_edit_as_one_cell() -> None:
    obj = FloatingObject(
        id=1, rotation=60.0, xfrm_size=(200.0, 50.0), anchor_type=AnchorType.ONE_CELL
    )
    assert unrotated_size(obj, 50, 200) == (200, 50)
    assert unrotated_size(obj, 200, 50) == (200, 50)  # a oneCellAnchor's own extent


@pytest.mark.parametrize("kind", list(AnchorType))
def test_turning_keeps_size_and_centre(kind: AnchorType) -> None:
    geometry = SheetDataModel().geometry
    obj = _shape()
    obj.anchor_type = kind
    before = object_sheet_rect(obj, geometry)
    for angle in (30, 50, 90, 140, 50, 30, 200, 300, 0):
        rotate_object(obj, geometry, angle)
        assert object_sheet_rect(obj, geometry) == before
        assert obj.rotation == angle


@pytest.mark.parametrize("angle", [30.0, 60.0, 90.0, 150.0])
def test_turned_shape_saves_the_anchor_excel_expects(tmp_path: Path, angle: float) -> None:
    book = read_xlsx(FIXTURE)
    sheet = book.sheets[0]
    shape = FloatingObject(id=1, kind="rect")
    set_object_sheet_rect(shape, sheet.geometry, 300, 300, 300, 40)
    rotate_object(shape, sheet.geometry, angle)
    sheet.drawings = [shape]
    before = object_sheet_rect(shape, sheet.geometry)
    assert before == (300, 300, 300, 40)
    out = tmp_path / "out.xlsx"
    write_xlsx(book, out)
    again = read_xlsx(out).sheets[0]
    obj = again.drawings[0]
    assert obj.rotation == pytest.approx(angle)
    assert object_sheet_rect(obj, again.geometry) == before
    tall = obj.to_point.row - obj.from_point.row > 5
    assert tall == frame_is_swapped(angle)


@pytest.mark.parametrize("angle", [30.0, 60.0])
def test_handles_of_a_turned_shape_pull_along_its_sides(qtbot, angle: float) -> None:
    sheet = SheetDataModel()
    obj = _shape(angle)
    sheet.drawings = [obj]
    layer = _layer(qtbot, sheet)
    layer.show()
    layer.select_object(obj)
    old = layer.object_frame(obj)
    grip = _on_screen(old, angle, old.width() / 2, 0)
    far_end = _on_screen(old, angle, -old.width() / 2, 0)
    assert layer.hit_test(grip.x(), grip.y()) == (obj, HandleType.E)

    target = _on_screen(old, angle, old.width() / 2 + 50, 0)
    qtbot.mousePress(layer, Qt.MouseButton.LeftButton, pos=grip)
    qtbot.mouseMove(layer, target)
    qtbot.mouseRelease(layer, Qt.MouseButton.LeftButton, pos=target)

    new = layer.object_frame(obj)
    assert new.width() == pytest.approx(old.width() + 50, abs=2)
    assert new.height() == old.height()
    kept = _on_screen(new, angle, -new.width() / 2, 0)
    assert (kept - far_end).manhattanLength() <= 4


def test_moving_a_turned_shape_keeps_its_frame(qtbot) -> None:
    sheet = read_xlsx(FIXTURE).sheets[0]
    layer = _layer(qtbot, sheet)
    obj = next(d for d in sheet.drawings if d.text == "jobbra 46")
    old = layer.object_frame(obj)
    layer.move_objects_by([obj], 10, 20)
    assert layer.object_frame(obj) == old.translated(10, 20)
