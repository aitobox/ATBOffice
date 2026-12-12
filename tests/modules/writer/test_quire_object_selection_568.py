# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Object selection: nudge, clipboard, multi-select, align/distribute, IME, handles (#568)."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QGuiApplication, QInputMethodEvent, QKeyEvent
from PySide6.QtTest import QTest

from atboffice.modules.writer.models.document import (
    Document,
    Paragraph,
    Story,
    TextItem,
    plain_text,
    reindex,
)
from atboffice.modules.writer.models.drawing import (
    FloatProperties,
    PictureItem,
    PositionH,
    PositionV,
    TextBoxItem,
    WrapMode,
)
from atboffice.modules.writer.views import float_edit

TEXT = "Lorem ipsum dolor sit amet consectetur adipiscing elit sed do eiusmod tempor " * 4


@pytest.fixture(autouse=True)
def _clear_clipboard(qapp):
    yield
    cb = QGuiApplication.clipboard()
    if cb is not None:
        cb.clear()


def _float(name: str, x: float, y: float, w: float = 60.0, h: float = 40.0) -> PictureItem:
    return PictureItem(
        name=name,
        width=w,
        height=h,
        raw_data={"bytes": b"", "ext": "png"},
        image_part=f"media/{name}",
        float_pr=FloatProperties(
            wrap=WrapMode.IN_FRONT,
            pos_h=PositionH(rel="page", offset=x),
            pos_v=PositionV(rel="page", offset=y),
        ),
    )


def _canvas(doc: Document):
    from atboffice.modules.writer.views.canvas_view import WriterCanvasView

    reindex(doc)
    view = WriterCanvasView()
    view.resize(900, 700)
    view.set_document(doc)
    return view


def _doc_with(*items) -> Document:
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem(TEXT), *items]), Paragraph(runs=[TextItem("End")])]
    return doc


def _pictures(view) -> list[PictureItem]:
    return [
        run
        for block in view.doc.main.blocks
        if isinstance(block, Paragraph)
        for run in block.runs
        if isinstance(run, PictureItem)
    ]


def _box(view, item):
    return float_edit.box_for_item(view.pagination.pages[0], item)


def _key(view, key: Qt.Key, mods=Qt.KeyboardModifier.NoModifier) -> None:
    view.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, key, mods))


def _vp(view, pt: QPointF) -> QPoint:
    rect = view.page_rect_canvas(0)
    return view.canvas_to_viewport(
        QPointF(rect.left() + view.pt_to_px(pt.x()), rect.top() + view.pt_to_px(pt.y()))
    ).toPoint()


# ---------------------------------------------------------------- Q13: nudge


def test_arrow_keys_nudge_the_selected_object_as_one_undo_step(qapp) -> None:
    pic = _float("a.png", 200.0, 300.0)
    view = _canvas(_doc_with(pic))
    view.select_float(0, pic)
    steps = view.history.stack.count()
    for _ in range(3):
        _key(view, Qt.Key.Key_Right)
    _key(view, Qt.Key.Key_Down)
    pic = view.selected_float()
    assert pic is not None
    assert pic.float_pr.pos_h.offset > 200.0
    assert pic.float_pr.pos_v.offset > 300.0
    assert view.history.stack.count() == steps + 1  # the burst is one step
    view.history.undo()
    restored = _pictures(view)[0]
    assert restored.float_pr.pos_h.offset == pytest.approx(200.0)
    assert restored.float_pr.pos_v.offset == pytest.approx(300.0)


def test_ctrl_arrow_nudges_by_one_point(qapp) -> None:
    pic = _float("a.png", 200.0, 300.0)
    view = _canvas(_doc_with(pic))
    view.select_float(0, pic)
    _key(view, Qt.Key.Key_Left, Qt.KeyboardModifier.ControlModifier)
    assert view.selected_float().float_pr.pos_h.offset == pytest.approx(199.0)


def test_arrow_keys_nudge_every_selected_object(qapp) -> None:
    a = _float("a.png", 100.0, 300.0)
    b = _float("b.png", 300.0, 300.0)
    view = _canvas(_doc_with(a, b))
    view.select_float(0, a)
    view.add_float_to_selection(0, b)
    _key(view, Qt.Key.Key_Up)
    offsets = sorted(p.float_pr.pos_v.offset for p in _pictures(view))
    assert offsets[0] < 300.0 and offsets[1] < 300.0


# ---------------------------------------------------------------- Q13: clipboard


def test_copy_and_paste_a_floating_object(qapp) -> None:
    pic = _float("a.png", 200.0, 300.0)
    view = _canvas(_doc_with(pic))
    view.select_float(0, pic)
    view.copy()
    mime = QGuiApplication.clipboard().mimeData()
    assert mime is not None and mime.hasFormat(float_edit.OBJECT_MIME)
    view.paste()
    pics = _pictures(view)
    assert len(pics) == 2
    assert pics[0] is not pics[1]
    assert pics[1].float_pr is not None
    assert view.selected_float() is not None
    view.history.undo()
    assert len(_pictures(view)) == 1


def test_cut_removes_the_object_and_paste_brings_it_back(qapp) -> None:
    pic = _float("a.png", 200.0, 300.0)
    view = _canvas(_doc_with(pic))
    before_text = plain_text(view.doc.main.blocks[0])
    view.select_float(0, pic)
    view.cut()
    assert _pictures(view) == []
    assert plain_text(view.doc.main.blocks[0]) == before_text  # the text stays
    view.paste()
    pics = _pictures(view)
    assert len(pics) == 1
    assert pics[0].float_pr.pos_h.offset == pytest.approx(200.0)


def test_ctrl_c_with_an_object_selected_copies_the_object_not_the_text(qapp) -> None:
    pic = _float("a.png", 200.0, 300.0)
    view = _canvas(_doc_with(pic))
    view.controller.select_all()
    view.select_float(0, pic)
    QGuiApplication.clipboard().setText("before")
    _key(view, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
    mime = QGuiApplication.clipboard().mimeData()
    assert mime is not None and mime.hasFormat(float_edit.OBJECT_MIME)
    assert view.selected_float() is pic  # the object stays selected
    _key(view, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
    assert len(_pictures(view)) == 2


# ---------------------------------------------------------------- Q13: multi-select


def test_shift_click_adds_an_object_to_the_selection(qapp) -> None:
    a = _float("a.png", 100.0, 300.0)
    b = _float("b.png", 300.0, 400.0)
    view = _canvas(_doc_with(a, b))
    fa, fb = _box(view, a), _box(view, b)
    view._float_press(0, QPointF(fa.x + 5, fa.y + 5))
    view._float_drag = None
    view._float_press(0, QPointF(fb.x + 5, fb.y + 5), shift=True)
    view._float_drag = None
    assert {id(it) for it in view.selected_floats()} == {id(a), id(b)}
    # Shift+click on a selected object takes it out again.
    view._float_press(0, QPointF(fb.x + 5, fb.y + 5), shift=True)
    view._float_drag = None
    assert view.selected_floats() == [a]


def test_rubber_band_selects_the_objects_inside_it(qapp) -> None:
    a = _float("a.png", 100.0, 300.0)
    b = _float("b.png", 200.0, 320.0)
    c = _float("c.png", 400.0, 600.0)
    view = _canvas(_doc_with(a, b, c))
    view.show()
    view.set_object_select_mode(True)
    start = _vp(view, QPointF(90.0, 290.0))
    end = _vp(view, QPointF(270.0, 370.0))
    QTest.mousePress(
        view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start
    )
    QTest.mouseMove(view.viewport(), end)
    QTest.mouseRelease(
        view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, end
    )
    assert {id(it) for it in view.selected_floats()} == {id(a), id(b)}
    view.hide()


def test_align_left_and_distribute_work_across_the_selection(qapp) -> None:
    a = _float("a.png", 100.0, 300.0)
    b = _float("b.png", 250.0, 400.0)
    c = _float("c.png", 420.0, 500.0)
    view = _canvas(_doc_with(a, b, c))
    view.select_float(0, a)
    view.add_float_to_selection(0, b)
    view.add_float_to_selection(0, c)
    assert view.align_selected_objects("left") is True
    xs = [_box(view, p).x for p in _pictures(view)]
    assert xs == pytest.approx([100.0, 100.0, 100.0])
    view.history.undo()
    pics = _pictures(view)
    view.select_float(0, pics[0])
    view.add_float_to_selection(0, pics[1])
    view.add_float_to_selection(0, pics[2])
    # Make the gaps uneven first, then distribute them evenly.
    assert view.distribute_selected_objects("vertical") is True
    tops = sorted(_box(view, p).y for p in _pictures(view))
    gaps = [tops[1] - tops[0], tops[2] - tops[1]]
    assert gaps[0] == pytest.approx(gaps[1])
    assert view.distribute_selected_objects("horizontal") is True
    boxes = sorted((_box(view, p) for p in _pictures(view)), key=lambda fb: fb.x)
    assert boxes[1].x - (boxes[0].x + boxes[0].w) == pytest.approx(
        boxes[2].x - (boxes[1].x + boxes[1].w)
    )


def test_distribute_and_extra_align_actions_are_registered(qapp) -> None:
    from atboffice.ui.shell.quire_window import QuireWindow

    win = QuireWindow()
    try:
        for aid in (
            "draw_align_center",
            "draw_align_right",
            "draw_align_top",
            "draw_align_middle",
            "draw_align_bottom",
            "draw_distribute_h",
            "draw_distribute_v",
        ):
            assert win.action_registry.get_spec(aid) is not None, aid
    finally:
        win.set_modified(False)
        win.close()


# ---------------------------------------------------------------- Q14: IME


def test_ime_input_with_a_text_box_selected_goes_into_the_box(qapp) -> None:
    box = TextBoxItem(
        width=150.0,
        height=60.0,
        float_pr=FloatProperties(
            wrap=WrapMode.IN_FRONT,
            pos_h=PositionH(rel="page", offset=200.0),
            pos_v=PositionV(rel="page", offset=300.0),
        ),
    )
    box.story = Story(kind="textbox", blocks=[Paragraph()])
    view = _canvas(_doc_with(box))
    body_text = plain_text(view.doc.main.blocks[0])
    view.select_float(0, box)
    ev = QInputMethodEvent("", [])
    ev.setCommitString("你好")
    view.inputMethodEvent(ev)
    owner = view.controller.drawing_owner()
    assert owner is not None
    story_text = "".join(plain_text(p) for p in owner.story.blocks if isinstance(p, Paragraph))
    assert story_text == "你好"
    assert plain_text(view.doc.main.blocks[0]) == body_text


# ---------------------------------------------------------------- Q15: handles


def test_inline_pictures_have_no_rotate_handle(qapp) -> None:
    pic = PictureItem(name="i.png", width=60.0, height=40.0, raw_data={"bytes": b"", "ext": "png"})
    view = _canvas(_doc_with(pic))
    fb = float_edit.box_for_item(view.pagination.pages[0], pic)
    assert fb is not None
    knob = float_edit.rotate_point(fb.x, fb.y, fb.w, fb.h)
    assert float_edit.handle_at(fb, knob, 2.0) is None


def test_selection_frame_follows_rotation(qapp) -> None:
    pic = _float("r.png", 200.0, 300.0, w=100.0, h=40.0)
    pic.rotation = 90.0
    view = _canvas(_doc_with(pic))
    fb = _box(view, pic)
    box, angle = float_edit.selection_frame(fb)
    assert angle == pytest.approx(90.0)
    cx, cy = box[0] + box[2] / 2, box[1] + box[3] / 2
    # Rotated 90 degrees clockwise, the east handle sits below the centre.
    east = QPointF(cx, cy + box[2] / 2)
    assert float_edit.handle_at(fb, east, 2.0) == "e"
    assert float_edit.handle_at(fb, QPointF(box[0] + box[2], cy), 2.0) is None


def test_shift_locks_aspect_ratio_in_the_resize_preview() -> None:
    drag = float_edit.FloatDrag(0, None, "se", QPointF(100, 100), (0.0, 0.0, 100.0, 50.0))
    drag.current = QPointF(200, 100)
    assert float_edit.preview_box(drag) == pytest.approx((0.0, 0.0, 200.0, 50.0))
    drag.lock_aspect = True
    assert float_edit.preview_box(drag) == pytest.approx((0.0, 0.0, 200.0, 100.0))
    drag_nw = float_edit.FloatDrag(0, None, "nw", QPointF(0, 0), (0.0, 0.0, 100.0, 50.0))
    drag_nw.current = QPointF(-100, 0)
    drag_nw.lock_aspect = True
    assert float_edit.preview_box(drag_nw) == pytest.approx((-100.0, -50.0, 200.0, 100.0))
