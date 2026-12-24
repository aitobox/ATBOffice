# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Wrap outlines: vertical distances, open areas, and Edit Wrap Points (#937)."""

from __future__ import annotations

import zipfile

import pytest
from PySide6.QtCore import QPointF, QRect, Qt
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.layout.wrap import (
    FloatBox,
    calculate_line_segments,
    polygon_intervals,
)
from atboffice.modules.writer.models.document import Document, Paragraph, TextItem, reindex
from atboffice.modules.writer.models.drawing import (
    FloatProperties,
    PositionH,
    PositionV,
    ShapeItem,
    WrapDist,
    WrapMode,
    WrapSide,
)
from atboffice.modules.writer.models.wrap_points import set_wrap_points
from atboffice.modules.writer.views import wrap_points
from atboffice.modules.writer.views.wrap_outline import (
    auto_wrap_polygon,
    concave_outline,
    outline_from_image,
)

TEXT = "Lorem ipsum dolor sit amet consectetur adipiscing elit sed do eiusmod tempor " * 6


def _image(*holes: QRect, full: bool = True) -> QImage:
    image = QImage(120, 120, QImage.Format.Format_ARGB32)
    image.fill(QColor("black") if full else Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
    for hole in holes:
        painter.fillRect(hole, Qt.GlobalColor.transparent)
    painter.end()
    return image


@pytest.mark.parametrize("mode", [WrapMode.TIGHT, WrapMode.THROUGH])
def test_outlines_keep_the_distance_above_and_below(mode) -> None:
    fb = FloatBox(100, 100, 100, 50, mode, WrapSide.BOTH, WrapDist(20, 10, 0, 0))
    fb.polygon = [(100, 100), (200, 100), (200, 150), (100, 150)]

    def free(y: float) -> bool:
        return calculate_line_segments(0, 400, y, 12.0, [fb]) == [(0, 400)]

    assert free(67.0)  # ends at 79, 21 above the object
    assert not free(70.0)
    assert not free(159.0)  # 9 below
    assert free(160.5)


def test_through_wrapping_keeps_bays_and_openings_open() -> None:
    bay, hole = QRect(0, 0, 60, 40), QRect(40, 60, 40, 40)
    image = _image(bay, hole)
    outline = concave_outline(image)
    assert outline is not None
    assert outline[0] == outline[-1]
    assert len(outline) < 24
    assert polygon_intervals(outline, 0.1, 0.2) == [pytest.approx((0.5, 1.0), abs=0.03)]
    through = polygon_intervals(outline, 0.6, 0.75)
    assert through == [
        pytest.approx((0.0, 1 / 3), abs=0.03),
        pytest.approx((2 / 3, 1.0), abs=0.03),
    ]
    # Tight wrapping still gets the plain silhouette.
    assert polygon_intervals(outline_from_image(image) or [], 0.6, 0.75) == [(0.0, 1.0)]


def test_a_round_outline_is_short_and_close_to_the_shape() -> None:
    image = QImage(300, 300, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setBrush(QColor("black"))
    painter.drawEllipse(0, 0, 299, 299)
    painter.end()
    outline = concave_outline(image)
    assert outline is not None and len(outline) < 40
    ((left, right),) = polygon_intervals(outline, 0.49, 0.51)
    assert (left, right) == (pytest.approx(0.0, abs=0.04), pytest.approx(1.0, abs=0.04))
    assert concave_outline(_image(QRect(0, 0, 120, 120))) is None


def test_separate_parts_share_one_outline() -> None:
    image = _image(QRect(0, 50, 120, 20))
    outline = concave_outline(image)
    assert outline is not None
    assert polygon_intervals(outline, 0.45, 0.55) == []
    assert polygon_intervals(outline, 0.1, 0.2) == [(0.0, 1.0)]
    assert polygon_intervals(outline, 0.8, 0.9) == [(0.0, 1.0)]


@pytest.fixture
def view(qtbot):
    from atboffice.modules.writer.views.canvas_view import WriterCanvasView

    shape = ShapeItem(id=7, name="Shape 7", width=120.0, height=80.0)
    shape.float_pr = FloatProperties(
        wrap=WrapMode.TIGHT,
        pos_h=PositionH(rel="page", offset=200.0),
        pos_v=PositionV(rel="page", offset=120.0),
        wrap_polygon=[(0.0, 0.0), (0.0, 1.0), (1.0, 1.0), (1.0, 0.0), (0.0, 0.0)],
    )
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[shape, TextItem(TEXT)])]
    reindex(doc)
    view = WriterCanvasView()
    qtbot.addWidget(view)
    view.resize(1000, 1000)
    view.set_document(doc)
    view.show()
    view.select_float(0, shape)
    return view


def _vp(view, x: float, y: float):
    origin = view.page_rect_canvas(0).topLeft()
    return view.canvas_to_viewport(origin + QPointF(view.pt_to_px(x), view.pt_to_px(y))).toPoint()


def _drag(view, qtbot, start, end) -> None:
    left = Qt.MouseButton.LeftButton
    qtbot.mousePress(view.viewport(), left, pos=_vp(view, *start))
    qtbot.mouseMove(view.viewport(), _vp(view, *end))
    qtbot.mouseRelease(view.viewport(), left, pos=_vp(view, *end))


def _points(view) -> list[tuple[float, float]]:
    return view.selected_float().float_pr.wrap_polygon


def test_points_are_dragged_added_and_deleted_undoably(view, qtbot) -> None:
    before = list(_points(view))
    wrap_points.start(view)
    assert view.wrap_points_mode
    view.viewport().grab()  # paints the outline

    _drag(view, qtbot, (320.0, 120.0), (350.0, 110.0))
    moved = _points(view)
    assert moved[3] == (pytest.approx(1.25, abs=0.02), pytest.approx(-0.125, abs=0.02))
    assert view.selected_float().float_pr.wrap_polygon_edited
    assert (view.selected_float().width, view.wrap_points_mode) == (120.0, True)

    _drag(view, qtbot, (200.0, 160.0), (180.0, 160.0))  # the middle of the left side
    assert len(_points(view)) == len(before) + 1
    assert min(x for x, _y in _points(view)) == pytest.approx(-20 / 120, abs=0.02)

    ctrl = Qt.KeyboardModifier.ControlModifier
    qtbot.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, ctrl, pos=_vp(view, 180.0, 160.0))
    assert _points(view) == moved

    for _ in range(3):
        view.undo()
    assert _points(view) == before


def test_escape_drops_a_drag_and_then_ends_the_mode(view, qtbot) -> None:
    before = list(_points(view))
    wrap_points.start(view)
    qtbot.mousePress(view.viewport(), Qt.MouseButton.LeftButton, pos=_vp(view, 320.0, 120.0))
    qtbot.mouseMove(view.viewport(), _vp(view, 360.0, 120.0))
    qtbot.keyClick(view, Qt.Key.Key_Escape)
    qtbot.mouseRelease(view.viewport(), Qt.MouseButton.LeftButton, pos=_vp(view, 360.0, 120.0))
    assert _points(view) == before
    assert view.wrap_points_mode
    qtbot.keyClick(view, Qt.Key.Key_Escape)
    assert not view.wrap_points_mode
    assert view.selected_float() is not None


def test_a_click_elsewhere_ends_the_mode(view, qtbot) -> None:
    wrap_points.start(view)
    qtbot.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=_vp(view, 150.0, 300.0))
    assert not view.wrap_points_mode


def test_the_mode_ends_with_its_object(view, qtbot) -> None:
    wrap_points.start(view)
    qtbot.keyClick(view, Qt.Key.Key_Delete)
    view.insert_shape("rect", 0, (200.0, 300.0, 80.0, 40.0))
    item = next(r for b in view.doc.main.blocks for r in b.runs if getattr(r, "float_pr", None))
    view.select_float(0, item)
    assert not view.wrap_points_mode


def test_the_points_of_a_turned_object_turn_with_it(view, qtbot) -> None:
    item = view.selected_float()
    item.rotation = 90.0
    view.refresh_layout()
    wrap_points.start(view)
    # The box is 120 x 80 about (260, 160): its top left corner is now at the top right.
    _drag(view, qtbot, (300.0, 100.0), (310.0, 100.0))
    assert _points(view)[0] == (pytest.approx(0.0, abs=0.02), pytest.approx(-0.125, abs=0.02))


def test_moving_a_point_of_a_square_object_makes_it_tight(view, qtbot) -> None:
    view.selected_float().float_pr.wrap = WrapMode.SQUARE
    view.refresh_layout()
    wrap_points.start(view)
    assert view.selected_float().float_pr.wrap == WrapMode.SQUARE
    _drag(view, qtbot, (320.0, 120.0), (340.0, 120.0))
    assert view.selected_float().float_pr.wrap == WrapMode.TIGHT


def test_through_wrapping_replaces_only_an_outline_nobody_edited(view) -> None:
    from atboffice.modules.writer.views.canvas_object_commands import set_wrap_mode

    fp = view.selected_float().float_pr
    fp.wrap_polygon = auto_wrap_polygon(view, view.selected_float())
    set_wrap_mode(view, "through")
    assert len(_points(view)) < 10
    mine = [(0.0, 0.0), (0.5, 1.0), (1.0, 0.0)]
    set_wrap_points(view.selected_float(), mine)
    set_wrap_mode(view, "tight")
    set_wrap_mode(view, "through")
    assert _points(view) == [*mine, mine[0]]


def test_edited_points_are_saved_and_unedited_ones_left_alone(tmp_path, view) -> None:
    path, again = tmp_path / "a.docx", tmp_path / "b.docx"
    write_docx(view.doc, path)
    doc = read_docx(path)
    write_docx(doc, again)
    for name in (path, again):
        with zipfile.ZipFile(name) as z:
            assert b'wrapPolygon edited="0"' in z.read("word/document.xml")

    item = next(r for r in doc.main.blocks[0].runs if getattr(r, "float_pr", None))
    assert set_wrap_points(item, [(0.0, 0.0), (0.5, 1.25), (1.0, 0.0)])
    assert not set_wrap_points(item, [(0.0, 0.0), (1.0, 1.0)])
    write_docx(doc, again)
    with zipfile.ZipFile(again) as z:
        assert z.read("word/document.xml").count(b"<wp:wrapPolygon") == 1
    fp = next(
        r.float_pr for r in read_docx(again).main.blocks[0].runs if getattr(r, "float_pr", None)
    )
    assert fp.wrap_polygon_edited
    assert fp.wrap_polygon == [(0.0, 0.0), (0.5, 1.25), (1.0, 0.0), (0.0, 0.0)]


def test_the_command_and_the_menu(qtbot) -> None:
    from atboffice.ui.shell.quire_window import QuireWindow

    win = QuireWindow()
    qtbot.addWidget(win)
    win.show()
    canvas = win.writer_view.canvas_view
    canvas.insert_shape("rect", 0, (100.0, 200.0, 80.0, 40.0))
    points = [[0, 0], [0.5, 1.5], [1, 0]]
    done = win.run_command("quire.object.set_wrap_points", {"object": 0, "points": points})
    assert done.ok and done.data == {"points": 3, "wrap": "tight"}
    bad = {"object": 0, "points": points[:2]}
    assert not win.run_command("quire.object.set_wrap_points", bad).ok
    item = next(r for b in canvas.doc.main.blocks for r in b.runs if getattr(r, "float_pr", None))
    canvas.select_float(0, item)
    win.action_registry.trigger_action("edit_wrap_points")
    assert canvas.wrap_points_mode
    win.action_registry.trigger_action("edit_wrap_points")
    assert not canvas.wrap_points_mode
    win.set_modified(False)
    win.close()
