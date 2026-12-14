# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#623: the Slides pane and Slide Sorter handle several slides like PowerPoint.

The Slides pane takes Shift/Ctrl multi-selection, Delete, Ctrl+D and a context
menu; a drag drops slides where the drop indicator is; the Sorter menu has the
clipboard, New Slide, Layout and Transition; copied slides get stable unique ids.
"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QMimeData, QPointF, Qt
from PySide6.QtGui import QDropEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractItemView, QApplication

from atboffice.core.i18n import safe_tr
from atboffice.modules.presentation.models.slide import create_slide
from atboffice.ui.shell.lectern_window import LecternWindow


@pytest.fixture
def win(qapp):
    window = LecternWindow()
    window.resize(1200, 800)
    window.show()
    pres = window.presentation_view.presentation
    design = pres.get_design_for_slide(None)
    pres.slides[:] = [
        create_slide("title", design, slide_id="s1"),
        create_slide("text", design, slide_id="s2"),
        create_slide("text", design, slide_id="s3"),
    ]
    window.presentation_view.workspace.load_presentation(pres)
    window.history.reset()
    window.set_modified(False)
    yield window
    window.set_modified(False)
    window.close()


def _ws(window: LecternWindow):
    return window.presentation_view.workspace


def _ids(window: LecternWindow) -> list[str]:
    return [s.id for s in window.presentation_view.presentation.slides]


def _settle(window: LecternWindow) -> None:
    QApplication.processEvents()
    QApplication.processEvents()
    window.history.flush()


def _click_row(window: LecternWindow, row: int, mods=Qt.KeyboardModifier.NoModifier) -> None:
    lst = _ws(window).thumbnail_list
    rect = lst.visualItemRect(lst.item(row))
    QTest.mouseClick(lst.viewport(), Qt.MouseButton.LeftButton, mods, rect.center())
    QApplication.processEvents()


def _labels(menu) -> list[str]:
    return [a.text() for a in menu.actions() if not a.isSeparator()]


def _action(menu, label_src: str):
    label = safe_tr(label_src)
    for act in menu.actions():
        if act.text() == label:
            return act
    raise AssertionError(f"{label!r} not in {_labels(menu)}")


def test_slides_pane_takes_shift_and_ctrl_multi_selection(win):
    ws = _ws(win)
    lst = ws.thumbnail_list
    assert lst.selectionMode() == QAbstractItemView.SelectionMode.ExtendedSelection
    _click_row(win, 0)
    _click_row(win, 2, Qt.KeyboardModifier.ControlModifier)
    assert sorted(i.row() for i in lst.selectedIndexes()) == [0, 2]
    assert ws._selected_slide_indices() == [0, 2]
    _click_row(win, 0)
    _click_row(win, 1, Qt.KeyboardModifier.ShiftModifier)
    assert ws._selected_slide_indices() == [0, 1]


def test_delete_key_in_slides_pane_deletes_the_selected_slides(win):
    ws = _ws(win)
    _click_row(win, 0)
    _click_row(win, 2, Qt.KeyboardModifier.ControlModifier)
    ws.thumbnail_list.setFocus()
    QTest.keyClick(ws.thumbnail_list, Qt.Key.Key_Delete)
    _settle(win)
    assert _ids(win) == ["s2"]
    assert ws.thumbnail_list.count() == 1
    assert win.is_modified is True
    win.undo()
    assert _ids(win) == ["s1", "s2", "s3"]


def test_backspace_never_deletes_the_last_slide(win):
    ws = _ws(win)
    pres = win.presentation_view.presentation
    pres.slides[:] = pres.slides[:1]
    ws.load_presentation(pres)
    ws.thumbnail_list.setFocus()
    QTest.keyClick(ws.thumbnail_list, Qt.Key.Key_Backspace)
    assert _ids(win) == ["s1"]


def test_ctrl_d_in_slides_pane_duplicates_the_selection(win):
    ws = _ws(win)
    _click_row(win, 1)
    ws.thumbnail_list.setFocus()
    QTest.keyClick(ws.thumbnail_list, Qt.Key.Key_D, Qt.KeyboardModifier.ControlModifier)
    _settle(win)
    ids = _ids(win)
    assert len(ids) == 4 and ids[:2] == ["s1", "s2"] and ids[3] == "s3"
    assert ids[2] not in ("s1", "s2", "s3")
    assert ws.current_slide_index == 2
    assert win.is_modified is True


def test_slides_pane_has_a_context_menu(win):
    ws = _ws(win)
    lst = ws.thumbnail_list
    assert lst.contextMenuPolicy() == Qt.ContextMenuPolicy.CustomContextMenu
    _click_row(win, 1)
    menu = ws.build_slides_pane_menu(lst.visualItemRect(lst.item(1)).center())
    labels = _labels(menu)
    for src in (
        "剪切(&T)",
        "复制(&C)",
        "粘贴(&P)",
        "新建幻灯片(&N)",
        "复制幻灯片(&A)",
        "删除幻灯片(&D)",
        "隐藏幻灯片(&H)",
        "幻灯片版式(&L)...",
        "幻灯片设计(&D)...",
        "幻灯片切换(&T)...",
    ):
        assert safe_tr(src) in labels, src
    menu.deleteLater()


def test_context_menu_on_an_unselected_thumbnail_selects_it(win):
    ws = _ws(win)
    lst = ws.thumbnail_list
    _click_row(win, 0)
    menu = ws.build_slides_pane_menu(lst.visualItemRect(lst.item(2)).center())
    assert ws._selected_slide_indices() == [2]
    _action(menu, "删除幻灯片(&D)").trigger()
    _settle(win)
    assert _ids(win) == ["s1", "s2"]
    menu.deleteLater()


def test_context_menu_hide_hides_every_selected_slide(win):
    ws = _ws(win)
    lst = ws.thumbnail_list
    _click_row(win, 0)
    _click_row(win, 2, Qt.KeyboardModifier.ControlModifier)
    menu = ws.build_slides_pane_menu(lst.visualItemRect(lst.item(2)).center())
    _action(menu, "隐藏幻灯片(&H)").trigger()
    _settle(win)
    slides = win.presentation_view.presentation.slides
    assert [s.hidden for s in slides] == [True, False, True]
    assert win.is_modified is True
    menu.deleteLater()


def test_slides_pane_copy_and_paste_take_every_selected_slide(win):
    ws = _ws(win)
    _click_row(win, 0)
    _click_row(win, 2, Qt.KeyboardModifier.ControlModifier)
    ws.thumbnail_list.setFocus()
    win.copy()
    win.paste()
    _settle(win)
    ids = _ids(win)
    assert len(ids) == 5 and ids[:3] == ["s1", "s2", "s3"]
    assert len(set(ids)) == 5


def _drop_on(window: LecternWindow, row: int, below: bool) -> None:
    lst = _ws(window).thumbnail_list
    rect = lst.visualItemRect(lst.item(row))
    y = rect.bottom() - 2 if below else rect.top() + 2
    mime = lst.model().mimeData(lst.selectedIndexes())
    ev = QDropEvent(
        QPointF(rect.center().x(), y),
        Qt.DropAction.MoveAction,
        mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    lst.dropEvent(ev)
    QApplication.processEvents()


def test_drag_reorder_drops_at_the_drop_position(win):
    ws = _ws(win)
    _click_row(win, 0)
    _drop_on(win, 2, below=True)
    _settle(win)
    assert _ids(win) == ["s2", "s3", "s1"]
    assert ws.current_slide_index == 2
    win.undo()
    assert _ids(win) == ["s1", "s2", "s3"]


def test_drag_reorder_moves_every_selected_slide(win):
    _click_row(win, 0)
    _click_row(win, 1, Qt.KeyboardModifier.ShiftModifier)
    _drop_on(win, 2, below=True)
    _settle(win)
    assert _ids(win) == ["s3", "s1", "s2"]


def test_drag_onto_the_top_half_drops_before_that_slide(win):
    _click_row(win, 2)
    _drop_on(win, 1, below=False)
    _settle(win)
    assert _ids(win) == ["s1", "s3", "s2"]


def test_drop_of_foreign_data_moves_nothing(win):
    lst = _ws(win).thumbnail_list
    mime = QMimeData()
    mime.setText("hello")
    rect = lst.visualItemRect(lst.item(0))
    ev = QDropEvent(
        QPointF(rect.center()),
        Qt.DropAction.CopyAction,
        mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    lst.dropEvent(ev)
    assert _ids(win) == ["s1", "s2", "s3"]
    assert lst.count() == 3


def test_sorter_menu_has_clipboard_new_slide_layout_and_transition(win):
    win.set_view_mode("sorter")
    sorter = _ws(win).sorter_view
    menu = sorter.build_context_menu(0)
    labels = _labels(menu)
    for src in (
        "剪切(&T)",
        "复制(&C)",
        "粘贴(&P)",
        "新建幻灯片(&N)",
        "复制幻灯片(&A)",
        "删除幻灯片(&D)",
        "隐藏幻灯片(&H)",
        "幻灯片版式(&L)...",
        "幻灯片设计(&D)...",
        "幻灯片切换(&T)...",
    ):
        assert safe_tr(src) in labels, src
    menu.deleteLater()


def test_sorter_menu_new_slide_goes_after_the_selected_slide(win):
    win.set_view_mode("sorter")
    sorter = _ws(win).sorter_view
    menu = sorter.build_context_menu(0)
    _action(menu, "新建幻灯片(&N)").trigger()
    _settle(win)
    ids = _ids(win)
    assert len(ids) == 4 and ids[0] == "s1" and ids[2:] == ["s2", "s3"]
    assert win.is_modified is True
    menu.deleteLater()


def test_sorter_menu_cut_and_paste_move_a_slide(win):
    win.set_view_mode("sorter")
    sorter = _ws(win).sorter_view
    menu = sorter.build_context_menu(0)
    _action(menu, "剪切(&T)").trigger()
    _settle(win)
    assert _ids(win) == ["s2", "s3"]
    sorter.select_slide(1)
    menu2 = sorter.build_context_menu(1)
    _action(menu2, "粘贴(&P)").trigger()
    _settle(win)
    ids = _ids(win)
    assert ids[:2] == ["s2", "s3"] and len(ids) == 3
    menu.deleteLater()
    menu2.deleteLater()


def test_sorter_duplicate_and_paste_give_stable_unique_ids(win):
    win.set_view_mode("sorter")
    sorter = _ws(win).sorter_view
    pres = win.presentation_view.presentation
    src_shape_ids = {sh.id for sh in pres.slides[1].shapes}
    sorter.select_slide(1)
    sorter.duplicate_selected_slides()
    sorter.select_slide(1)
    sorter.copy_selected_slides()
    sorter.paste_slides()
    sorter.paste_slides()
    ids = _ids(win)
    assert len(ids) == 6 and len(set(ids)) == 6
    new_ids = [i for i in ids if i not in ("s1", "s2", "s3")]
    assert all(not i.startswith("slide_") for i in new_ids)
    for slide in pres.slides:
        if slide.id in new_ids:
            assert not ({sh.id for sh in slide.shapes} & src_shape_ids)
