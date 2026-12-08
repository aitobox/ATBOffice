# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Interactive header & footer editing on the Quire canvas (#517)."""

from __future__ import annotations

import copy
from typing import Any

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest

from atboffice.modules.writer.models.document import Document, Paragraph, TextItem, plain_text
from atboffice.modules.writer.models.properties import SectionProperties
from atboffice.ui.shell.quire_window import QuireWindow
from tests.gui.closed_loop import ClosedLoop

LEFT = Qt.MouseButton.LeftButton
NONE = Qt.KeyboardModifier.NoModifier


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


def _story_text(story: Any) -> str:
    return "\n".join(plain_text(b) for b in story.blocks if isinstance(b, Paragraph))


def _body(doc: Document) -> str:
    return "\n".join(plain_text(b) for b in doc.main.blocks if isinstance(b, Paragraph))


def _page_header(canvas: Any, page_idx: int = 0, kind: str = "hdr") -> Any:
    page = canvas.pagination.pages[page_idx]
    hf = page.header if kind == "hdr" else page.footer
    return hf.story if hf is not None else None


def test_double_click_header_places_the_caret_and_typing_goes_there(quire) -> None:
    canvas = quire.writer_view.canvas_view
    canvas.controller.insert_text("Body")
    page = canvas.pagination.pages[0]
    QTest.mouseDClick(
        canvas.viewport(), LEFT, NONE, _vp(canvas, 0, page.body_left + 20, page.body_top / 2)
    )
    assert canvas.hf_edit_kind == "hdr"
    story = canvas.controller.hf_story()
    assert story is not None and story is _page_header(canvas)

    QTest.keyClicks(canvas, "Head")
    assert "Head" in _story_text(_page_header(canvas))
    assert _body(canvas.doc) == "Body"
    _pg, pt, _h = canvas.controller.pos_to_canvas(canvas.controller.pos)
    assert pt.y() < canvas.pagination.pages[0].body_top  # caret drawn in the header

    canvas.controller.select_all()  # selects the header story only
    start, end = canvas.controller.selection.ordered_range(canvas.doc)
    assert canvas.controller.hf_story(start) is story
    canvas.grab()  # paints the header selection

    quire.toolbar_commands.close_header_footer()
    assert canvas.controller.hf_story() is None
    QTest.keyClicks(canvas, "!")
    assert "!" in _body(canvas.doc)


def test_header_footer_closed_loop(qtbot, tmp_path) -> None:
    loop = ClosedLoop(QuireWindow, tmp_path, qtbot)
    try:
        canvas = loop.win.writer_view.canvas_view

        def open_header(win: Any) -> None:
            win.action_registry.trigger_action("headerFooter")

        loop.edit(open_header, lambda win: None)  # creates the header story: one step

        def type_footer(win: Any) -> None:
            win.action_registry.trigger_action("hfSwitch")
            assert canvas.hf_edit_kind == "ftr"
            canvas.controller.insert_text("Foot 1")

        def has_footer(win: Any) -> None:
            c = win.writer_view.canvas_view
            assert "Foot 1" in _story_text(_page_header(c, 0, "ftr"))

        def no_footer(win: Any) -> None:
            story = _page_header(win.writer_view.canvas_view, 0, "ftr")
            assert story is None or "Foot 1" not in _story_text(story)

        loop.edit(type_footer, has_footer, steps=2)  # new footer story + typing
        loop.undo_redo(no_footer, has_footer, steps=2)
        loop.save_and_reopen(has_footer)
    finally:
        loop.close()


def test_hide_body_text_skips_the_body_while_editing(quire, monkeypatch) -> None:
    canvas = quire.writer_view.canvas_view
    canvas.controller.insert_text("Body")
    quire.action_registry.trigger_action("headerFooter")
    painted: list[Any] = []
    monkeypatch.setattr(canvas, "_paint_paragraph_frames", lambda *a, **k: painted.append(a[2]))
    canvas.grab()
    with_body = len(painted)
    quire.action_registry.trigger_action("hfShowText")
    assert canvas.doc.settings.get("hideBodyText")
    painted.clear()
    canvas.grab()
    assert len(painted) < with_body


def _two_section_doc() -> Document:
    doc = Document()
    first = Paragraph(runs=[TextItem("Section one")])
    first.sect = copy.deepcopy(SectionProperties())
    doc.main.blocks = [first, Paragraph(runs=[TextItem("Section two")])]
    return doc


def test_next_previous_and_link_to_previous_work_per_section(quire) -> None:
    canvas = quire.writer_view.canvas_view
    canvas.set_document(_two_section_doc())
    pages = canvas.pagination.pages
    assert len(pages) == 2 and pages[1].section_index == 1

    canvas.enter_header_footer_mode("hdr", 0)
    canvas.controller.insert_text("Shared")
    shared = _page_header(canvas, 0)
    assert _page_header(canvas, 1) is shared  # section 2 inherits (linked)

    quire.action_registry.trigger_action("hfNext")
    assert canvas.controller.hf_page == 1

    quire.action_registry.trigger_action("hfLinkPrev")  # unlink: own copy
    own = _page_header(canvas, 1)
    assert own is not shared and _story_text(own) == "Shared"
    canvas.controller.insert_text("Two ")
    assert _story_text(_page_header(canvas, 0)) == "Shared"
    assert "Two" in _story_text(_page_header(canvas, 1))

    quire.action_registry.trigger_action("hfLinkPrev")  # relink
    assert _page_header(canvas, 1) is _page_header(canvas, 0)

    quire.action_registry.trigger_action("hfPrev")
    assert canvas.controller.hf_page == 0
