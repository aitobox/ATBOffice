# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1371: each double-click opens the shape it meets, and text lies where its shape shows it."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest

from atboffice.drawing.preset_geometries.text_rect import preset_text_rect
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.models.text import Paragraph, TextBody, TextRun
from atboffice.modules.presentation.views.slide_canvas import SlideCanvasView
from tests.presentation.pptx_r9_helpers import load
from tests.presentation.views.edit_mode_helpers import (
    SCALE,
    extent,
    ink,
    likeness,
    picture,
    scene_of,
    scene_with,
)

LEFT = Qt.MouseButton.LeftButton
ISOMETRIC = "9e8c3df201cb__AutoShapes_3D_Rotation_Parallel__Isometric_Right_Up_"


@pytest.fixture
def view_of(qtbot):
    def show(scene) -> SlideCanvasView:
        view = SlideCanvasView(scene)
        qtbot.addWidget(view)
        view.resize(1100, 800)
        view.show()
        return view

    return show


def _open_by_mouse(view: SlideCanvasView, scene, shape: Shape) -> bool:
    item = scene.get_shape_item(shape.id)
    center = view.mapFromScene(item.sceneBoundingRect()).boundingRect().center()
    QTest.mouseClick(view.viewport(), LEFT, pos=center)
    assert [i.model.id for i in scene.selected_shape_items()] == [shape.id]
    QTest.mouseDClick(view.viewport(), LEFT, pos=center)
    return item.is_editing_text and item._text_editor is not None


@pytest.mark.parametrize("closed_first", [True, False])
@pytest.mark.parametrize(
    ("deck", "indexes"),
    [
        ("tdf173712-liststyle", (1, 2, 3, 4)),
        ("tdf151008_eaVertAnchor", (5, 2, 3, 4)),
        (ISOMETRIC, (2, 0, 4)),
    ],
)
def test_one_shape_after_another_opens(qapp, view_of, deck, indexes, closed_first) -> None:
    pres = load(deck)
    scene = scene_of(pres)
    view = view_of(scene)
    for index in indexes:
        shape = pres.slides[0].shapes[index]
        assert _open_by_mouse(view, scene, shape), shape.name
        others = [i for i in scene._items_by_id.values() if i.is_editing_text]
        assert [i.model.id for i in others] == [shape.id]
        if closed_first:
            scene.get_shape_item(shape.id).finish_text_editing()
            scene.clearSelection()


def test_a_double_click_leaves_the_mouse_to_others(qapp, view_of) -> None:
    pres = load("tdf173712-liststyle")
    scene = scene_of(pres)
    view = view_of(scene)
    assert _open_by_mouse(view, scene, pres.slides[0].shapes[1])
    assert scene.mouseGrabberItem() is None


def test_what_was_typed_is_kept_when_another_shape_opens(qapp, view_of) -> None:
    pres = load("tdf173712-liststyle")
    scene = scene_of(pres)
    view = view_of(scene)
    first, second = pres.slides[0].shapes[1:3]
    assert _open_by_mouse(view, scene, first)
    scene.get_shape_item(first.id)._text_editor.textCursor().insertText("typed")
    assert _open_by_mouse(view, scene, second)
    assert "typed" in first.text.plain_text


def test_the_text_of_a_pie_is_in_the_square_within_its_ellipse(qapp) -> None:
    area = preset_text_rect("pie", 200.0, 100.0)
    assert (area.left(), area.top()) == (pytest.approx(29.3, abs=0.1), pytest.approx(14.6, abs=0.1))
    assert (area.right(), area.bottom()) == (
        pytest.approx(170.7, abs=0.1),
        pytest.approx(85.4, abs=0.1),
    )
    pres = load("tdf149918_pie_textarea")
    (shape,) = pres.slides[0].shapes
    scene = scene_of(pres)
    idle = ink(picture(scene, shape, room=0.0), darker_than=60)
    editor = scene.get_shape_item(shape.id).start_text_editing()
    lines = editor.document().firstBlock().layout()
    text = editor.toPlainText()
    starts = [text[lines.lineAt(i).textStart() :] for i in range(lines.lineCount())]
    # As in PowerPoint, which breaks it into three lines.
    assert [start.split(" ")[0] for start in starts] == ["This", "shape.", "and"]
    assert likeness(idle, ink(picture(scene, shape, room=0.0), darker_than=60)) > 0.9
    assert extent(idle)[0] * 2 / SCALE == pytest.approx(0.146 * shape.w, abs=4)


def _solid(**text) -> Shape:
    run = TextRun(text="HHHHHH", size=24.0, color="#000000", font="Arial")
    body = TextBody(
        paragraphs=[Paragraph(level=0, props={"algn": "ctr"}, runs=[run])], anchor="ctr", **text
    )
    shape = Shape(id="s", type="shape", geom="rect", x=100, y=100, w=200, h=120, text=body)
    shape.fill.color = "#FFFFFF"
    shape.line = None
    shape.scene3d = {"camera": "isometricRightUp", "rig": "threePt", "light_dir": "t"}
    return shape


def _rise(shape: Shape) -> float:
    """How much higher the letters at the right stand than those at the left."""
    places = ink(picture(scene_with(shape), shape))
    left, _top, right, _bottom = extent(places)
    span = (right - left) // 6
    ys = [
        [y for x, y in places if test(x)]
        for test in (lambda x: x < left + span, lambda x: x > right - span)
    ]
    return sum(ys[0]) / len(ys[0]) - sum(ys[1]) / len(ys[1])


def test_text_lies_on_the_front_of_a_turned_shape(qapp) -> None:
    assert _rise(_solid()) > 15
    flat = _solid(scene3d={"xml": "<a:flatTx/>"})
    assert abs(_rise(flat)) < 2


def test_a_member_of_a_group_is_painted_alike(qapp) -> None:
    kid = _solid()
    alone = ink(picture(scene_with(kid), kid))
    kid = _solid()
    group = Shape(id="g", type="group", x=100, y=100, w=200, h=120, kids=[kid])
    assert likeness(alone, ink(picture(scene_with(group), group))) > 0.95


def test_a_shape_lies_flat_while_its_text_is_edited(qapp) -> None:
    pres = load(ISOMETRIC)
    shape = pres.slides[0].shapes[2]
    scene = scene_of(pres)
    item = scene.get_shape_item(shape.id)
    corner = QPointF(shape.x + shape.w - 12, shape.y + shape.h - 12)

    def at_corner():
        image = picture(scene, shape, room=0.0)
        return image.pixelColor(
            round((corner.x() - shape.x) * SCALE), round((corner.y() - shape.y) * SCALE)
        )

    assert at_corner().lightness() > 240  # turned, the shape leaves that corner free
    item.start_text_editing()
    assert at_corner().lightness() < 200
    item.finish_text_editing()
    assert at_corner().lightness() > 240
