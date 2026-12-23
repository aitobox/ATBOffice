# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Layout Options button and live reflow while a floating object is dragged (#839)."""

from __future__ import annotations

import copy

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QColor, QImage

from atboffice.modules.writer.models.document import Document, Paragraph, TextItem, reindex
from atboffice.modules.writer.models.drawing import (
    FloatProperties,
    PictureItem,
    PositionH,
    PositionV,
    WrapMode,
)
from atboffice.modules.writer.views import layout_options

TEXT = "Lorem ipsum dolor sit amet consectetur adipiscing elit sed do eiusmod tempor " * 6


def _view(qtbot, wrap: WrapMode | None):
    from atboffice.modules.writer.views.canvas_view import WriterCanvasView

    float_pr = None
    if wrap is not None:
        float_pr = FloatProperties(
            wrap=wrap,
            pos_h=PositionH(rel="margin", offset=100.0),
            pos_v=PositionV(rel="paragraph", offset=0.0),
        )
    pic = PictureItem(
        name="p.png",
        width=100.0,
        height=80.0,
        raw_data={"bytes": b"", "ext": "png"},
        image_part="media/p.png",
        float_pr=float_pr,
    )
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[pic, TextItem(TEXT)])] + [
        Paragraph(runs=[TextItem(TEXT)]) for _ in range(5)
    ]
    reindex(doc)
    view = WriterCanvasView()
    qtbot.addWidget(view)
    view.resize(1000, 800)
    view.set_document(doc)
    view.show()
    view.select_float(0, pic)
    return view, pic


def _lines(view) -> list[tuple[float, float, float]]:
    return [
        (round(frag.top + ln.top, 1), round(ln.indent_left, 1), round(ln.width, 1))
        for frag in view.pagination.pages[0].regions[0].columns[0].fragments
        for ln in frag.lines
    ]


def _vp(view, x: float, y: float) -> QPoint:
    page = view.page_rect_canvas(0)
    return QPoint(
        int(page.left() - view.horizontalScrollBar().value() + view.pt_to_px(x)),
        int(page.top() - view.verticalScrollBar().value() + view.pt_to_px(y)),
    )


def _box(view):
    return view._selected_float_box()[1]


# -- Layout Options ------------------------------------------------------------------


def test_a_selected_inline_picture_offers_layout_options(qtbot) -> None:
    view, pic = _view(qtbot, None)
    rect = layout_options.badge_rect(view)
    assert rect is not None
    box = _box(view)
    assert not rect.contains(QPointF(_vp(view, box.x + box.w, box.y)))  # clear of handles
    menu = layout_options.build_menu(view)
    choices = {a.data(): a for a in menu.actions() if a.data() is not None}
    assert list(choices) == [mode for mode, _label in layout_options.WRAP_CHOICES]
    assert [m for m, a in choices.items() if a.isChecked()] == [WrapMode.INLINE]

    choices[WrapMode.SQUARE].trigger()
    assert pic.float_pr.wrap is WrapMode.SQUARE
    assert view.selected_float() is pic  # ready to be dragged
    view.undo()
    assert view.doc.main.blocks[0].runs[0].float_pr is None


def test_clicking_the_button_opens_the_menu_and_keeps_the_selection(qtbot, monkeypatch) -> None:
    view, pic = _view(qtbot, None)
    opened: list[bool] = []
    build = layout_options.build_menu

    def built(canvas):
        menu = build(canvas)
        monkeypatch.setattr(menu, "popup", lambda *_a: opened.append(True))
        return menu

    monkeypatch.setattr(layout_options, "build_menu", built)
    centre = layout_options.badge_rect(view).center().toPoint()
    qtbot.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=centre)
    assert opened == [True]
    assert view.selected_float() is pic


def test_no_button_without_a_single_selected_object(qtbot) -> None:
    view, _pic = _view(qtbot, WrapMode.SQUARE)
    view.select_float(None, None)
    assert layout_options.badge_rect(view) is None
    image = QImage(view.viewport().size(), QImage.Format.Format_ARGB32)
    image.fill(QColor("white"))
    view.viewport().render(image)  # paints without it


def test_the_button_stays_in_view_beside_a_wide_picture(qtbot) -> None:
    view, pic = _view(qtbot, None)
    pic.width = 440.0
    view.refresh_layout()
    view.resize(500, 800)
    rect = layout_options.badge_rect(view)
    assert rect is not None
    assert view.viewport().rect().contains(rect.toRect())


# -- live reflow ---------------------------------------------------------------------


def _drag(qtbot, view, dx: float, dy: float) -> None:
    """Press on the object and move the pointer by (dx, dy) points, button held."""
    box = _box(view)
    start = _vp(view, box.x + box.w / 2, box.y + box.h / 2)
    end = _vp(view, box.x + box.w / 2 + dx, box.y + box.h / 2 + dy)
    qtbot.mousePress(view.viewport(), Qt.MouseButton.LeftButton, pos=start)
    qtbot.mouseMove(view.viewport(), end)
    view._drag_end = end


@pytest.mark.parametrize("wrap", [WrapMode.SQUARE, WrapMode.TOP_BOTTOM])
def test_text_moves_aside_before_the_button_is_released(qtbot, wrap: WrapMode) -> None:
    view, pic = _view(qtbot, wrap)
    before, placed = _lines(view), copy.deepcopy(pic.float_pr)
    _drag(qtbot, view, 60.0, 90.0)
    qtbot.waitUntil(lambda: _lines(view) != before, timeout=3000)
    preview = _lines(view)
    assert pic.float_pr == placed  # the document has not changed yet
    assert not view.can_undo()

    qtbot.mouseRelease(view.viewport(), Qt.MouseButton.LeftButton, pos=view._drag_end)
    assert view._float_drag is None and not view._float_reflow.active
    assert pic.float_pr != placed
    assert _lines(view) == preview  # what was shown is what you get
    view.undo()
    assert _lines(view) == before
    assert not view.can_undo()  # one step


def test_escape_puts_the_text_back(qtbot) -> None:
    view, pic = _view(qtbot, WrapMode.SQUARE)
    before, placed = _lines(view), copy.deepcopy(pic.float_pr)
    _drag(qtbot, view, 60.0, 90.0)
    qtbot.waitUntil(lambda: _lines(view) != before, timeout=3000)
    qtbot.keyClick(view, Qt.Key.Key_Escape)
    assert _lines(view) == before and pic.float_pr == placed
    assert view.selected_float() is pic
    qtbot.mouseRelease(view.viewport(), Qt.MouseButton.LeftButton, pos=view._drag_end)
    assert _lines(view) == before and not view.can_undo()


def test_moves_are_throttled(qtbot, monkeypatch) -> None:
    from atboffice.modules.writer.views import float_reflow

    view, _pic = _view(qtbot, WrapMode.SQUARE)
    runs: list[int] = []
    real = float_reflow.paginate_document
    monkeypatch.setattr(
        float_reflow, "paginate_document", lambda doc: (runs.append(1), real(doc))[1]
    )
    _drag(qtbot, view, 10.0, 10.0)
    for i in range(50):
        qtbot.mouseMove(view.viewport(), view._drag_end + QPoint(i % 2, 1 + i))
    assert len(runs) < 25
    qtbot.waitUntil(lambda: bool(runs), timeout=3000)
    view.cancel_float_drag()


def test_an_object_that_does_not_wrap_text_needs_no_reflow(qtbot) -> None:
    view, _pic = _view(qtbot, WrapMode.IN_FRONT)
    _drag(qtbot, view, 60.0, 90.0)
    qtbot.wait(120)
    assert not view._float_reflow.active
    view.cancel_float_drag()
