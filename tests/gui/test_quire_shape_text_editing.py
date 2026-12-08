# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Typing inside Quire text boxes and shapes (#513)."""

from __future__ import annotations

from typing import Any

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtTest import QTest

from atboffice.modules.writer.models.document import (
    Document,
    Paragraph,
    Story,
    TextItem,
    all_stories,
    drawing_stories,
    plain_text,
)
from atboffice.modules.writer.models.drawing import (
    FloatProperties,
    PositionH,
    PositionV,
    ShapeItem,
    TextBoxItem,
    WrapMode,
)
from atboffice.ui.shell.quire_window import QuireWindow
from tests.gui.closed_loop import ClosedLoop

NONE = Qt.KeyboardModifier.NoModifier
LEFT = Qt.MouseButton.LeftButton


@pytest.fixture
def quire(qtbot):
    win = QuireWindow()
    qtbot.addWidget(win)
    win.resize(1100, 800)
    win.show()
    yield win
    win.set_modified(False)
    win.close()


def _vp(canvas: Any, page_idx: int, x_pt: float, y_pt: float) -> QPoint:
    r = canvas.page_rect_canvas(page_idx)
    return QPoint(
        int(r.left() + canvas.pt_to_px(x_pt) - canvas.horizontalScrollBar().value()),
        int(r.top() + canvas.pt_to_px(y_pt) - canvas.verticalScrollBar().value()),
    )


def _shapes(doc: Document) -> list[Any]:
    return [
        run
        for story in all_stories(doc)
        for para in story.paras
        for run in para.runs
        if getattr(run, "t", "") in ("shape", "textbox")
    ]


def _story_text(item: Any) -> str:
    return "\n".join(plain_text(b) for b in item.story.blocks if isinstance(b, Paragraph))


def _body_text(doc: Document) -> str:
    return "\n".join(plain_text(b) for b in doc.main.blocks if isinstance(b, Paragraph))


def _box(canvas: Any, item: Any) -> tuple[int, Any]:
    found = canvas.controller.drawing_frame(item)
    assert found is not None, "shape is not laid out on a page"
    return found


def _double_click_into(canvas: Any, item: Any) -> None:
    page_idx, fb = _box(canvas, item)
    QTest.mouseDClick(canvas.viewport(), LEFT, NONE, _vp(canvas, page_idx, fb.x + 20, fb.y + 12))


def test_double_click_textbox_types_into_its_story(quire) -> None:
    canvas = quire.writer_view.canvas_view
    canvas.controller.insert_text("Body")
    quire.insert_shape("textbox")
    box = _shapes(canvas.doc)[0]
    _double_click_into(canvas, box)
    assert canvas.controller.drawing_owner() is box
    assert canvas.selected_float() is None

    canvas.controller.select_all()  # Ctrl+A selects the text box story only
    QTest.keyClicks(canvas, "Hi")
    assert _story_text(box) == "Hi"
    assert _body_text(canvas.doc) == "Body"

    QTest.keyClick(canvas, Qt.Key.Key_Return)
    QTest.keyClicks(canvas, "There")
    assert _story_text(box) == "Hi\nThere"
    QTest.keyClick(canvas, Qt.Key.Key_Backspace)
    QTest.keyClick(canvas, Qt.Key.Key_Left)
    QTest.keyClick(canvas, Qt.Key.Key_Left)
    QTest.keyClick(canvas, Qt.Key.Key_Delete)
    assert _story_text(box) == "Hi\nThr"
    assert quire.is_modified

    # The caret is drawn inside the shape box.
    page_idx, fb = _box(canvas, box)
    c_page, pt, _h = canvas.controller.pos_to_canvas(canvas.controller.pos)
    assert c_page == page_idx
    assert fb.x <= pt.x() <= fb.x + fb.w and fb.y <= pt.y() <= fb.y + fb.h

    # Esc leaves the text and selects the shape; the body is untouched.
    QTest.keyClick(canvas, Qt.Key.Key_Escape)
    assert canvas.controller.drawing_owner() is None
    assert canvas.selected_float() is box
    assert _body_text(canvas.doc) == "Body"


def test_enter_or_f2_on_selected_shape_edits_text_and_adds_a_story(quire) -> None:
    canvas = quire.writer_view.canvas_view
    quire.insert_shape("rect")
    rect = _shapes(canvas.doc)[0]
    assert rect.story is None and canvas.selected_float() is rect

    QTest.keyClick(canvas, Qt.Key.Key_F2)
    assert canvas.controller.drawing_owner() is rect
    QTest.keyClicks(canvas, "Label")
    assert _story_text(rect) == "Label"

    QTest.keyClick(canvas, Qt.Key.Key_Escape)
    assert canvas.selected_float() is rect
    QTest.keyClick(canvas, Qt.Key.Key_Return)
    assert canvas.controller.drawing_owner() is rect
    # Typing on a selected text box types into it instead of the body.
    QTest.keyClick(canvas, Qt.Key.Key_Escape)
    QTest.keyClicks(canvas, "!")
    assert _story_text(rect) == "Label!"


def test_clicking_outside_the_shape_returns_to_body_text(quire) -> None:
    canvas = quire.writer_view.canvas_view
    canvas.controller.insert_text("Body")
    quire.insert_shape("textbox")
    box = _shapes(canvas.doc)[0]
    _double_click_into(canvas, box)
    assert canvas.controller.drawing_owner() is box

    page = canvas.pagination.pages[0]
    QTest.mouseClick(
        canvas.viewport(), LEFT, NONE, _vp(canvas, 0, page.body_left + 2, page.body_top + 4)
    )
    assert canvas.controller.drawing_owner() is None
    QTest.keyClicks(canvas, "X")
    assert "X" in _body_text(canvas.doc)
    assert "X" not in _story_text(box)


def test_selection_inside_shape_never_spans_the_body(quire) -> None:
    canvas = quire.writer_view.canvas_view
    canvas.controller.insert_text("Body text")
    quire.insert_shape("textbox")
    box = _shapes(canvas.doc)[0]
    canvas.edit_float_text(box)
    ctl = canvas.controller
    ctl.select_all()
    start, end = ctl.selection.ordered_range(canvas.doc)
    story_ids = {p.id for p in box.story.blocks}
    assert start.para_id in story_ids and end.para_id in story_ids
    # Paints without touching body paragraphs (story-guarded highlight).
    canvas.grab()


def test_shape_text_closed_loop_undo_redo_and_docx_round_trip(qtbot, tmp_path) -> None:
    loop = ClosedLoop(QuireWindow, tmp_path, qtbot)
    try:
        canvas = loop.win.writer_view.canvas_view

        def setup(win: Any) -> None:
            win.insert_shape("textbox")

        loop.edit(setup, lambda win: None)
        box = _shapes(canvas.doc)[0]

        def type_in_box(win: Any) -> None:
            canvas.edit_float_text(box)
            canvas.controller.select_all()
            canvas.controller.insert_text("Inside")

        def has_text(win: Any) -> None:
            doc = win.writer_view.canvas_view.doc
            assert _story_text(_shapes(doc)[0]) == "Inside"
            assert "Inside" not in _body_text(doc)

        def placeholder(win: Any) -> None:
            assert _story_text(_shapes(win.writer_view.canvas_view.doc)[0]) != "Inside"

        loop.edit(type_in_box, has_text)
        loop.undo_redo(placeholder, has_text)
        loop.save_and_reopen(has_text)

        # The reopened shape keeps its verbatim XML; edits there must still be saved.
        reopened = loop.reopened
        r_canvas = reopened.writer_view.canvas_view
        r_box = _shapes(r_canvas.doc)[0]
        assert r_canvas.edit_float_text(r_box)
        r_canvas.controller.insert_text(" again")
        out = tmp_path / "second.docx"
        assert reopened.save_file(out, confirm_overwrite=False) is True
        third = QuireWindow()
        qtbot.addWidget(third)
        assert third.open_file(out) is True
        assert _story_text(_shapes(third.writer_view.canvas_view.doc)[0]) == "Inside again"
        third.set_modified(False)
        third.close()
    finally:
        loop.close()


def _textbox_doc() -> tuple[Document, TextBoxItem]:
    box = TextBoxItem(
        id=7,
        name="TB",
        width=150,
        height=60,
        float_pr=FloatProperties(
            wrap=WrapMode.IN_FRONT,
            pos_h=PositionH(rel="margin", offset=40.0),
            pos_v=PositionV(rel="paragraph", offset=10.0),
        ),
        story=Story(kind="textbox", blocks=[Paragraph(runs=[TextItem(text="Boxed")])]),
    )
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem(text="Anchor"), box])]
    return doc, box


def test_textbox_item_story_is_indexed_painted_editable_and_saved(quire, tmp_path) -> None:
    canvas = quire.writer_view.canvas_view
    doc, box = _textbox_doc()
    canvas.set_document(doc)
    assert [owner for owner, _ in drawing_stories(canvas.doc)] == [box]
    image = canvas.grab().toImage()
    assert not image.isNull()

    assert canvas.edit_float_text(box, None)
    canvas.controller.insert_text("!")
    assert _story_text(box) == "Boxed!"

    out = tmp_path / "textbox.docx"
    assert quire.save_file(out, confirm_overwrite=False) is True
    other = QuireWindow()
    try:
        assert other.open_file(out) is True
        shapes = _shapes(other.writer_view.canvas_view.doc)
        assert len(shapes) == 1 and isinstance(shapes[0], ShapeItem)
        assert _story_text(shapes[0]) == "Boxed!"
    finally:
        other.set_modified(False)
        other.close()


def test_shape_story_hit_testing_maps_points_inside_the_box(quire) -> None:
    canvas = quire.writer_view.canvas_view
    doc, box = _textbox_doc()
    canvas.set_document(doc)
    canvas.edit_float_text(box)
    page_idx, fb = _box(canvas, box)
    ctl = canvas.controller
    start = ctl.canvas_to_pos(page_idx, QPointF(fb.x + 1, fb.y + 8))
    end = ctl.canvas_to_pos(page_idx, QPointF(fb.x + fb.w - 1, fb.y + 8))
    para_id = box.story.blocks[0].id
    assert start.para_id == para_id == end.para_id
    assert start.offset == 0 and end.offset == len("Boxed")
