# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#619: slide commands live in the menus and New Slide inserts after the current slide."""

from __future__ import annotations

import copy

import pytest
from PySide6.QtWidgets import QApplication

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
        create_slide("twoContent", design, slide_id="s2"),
        create_slide("text", design, slide_id="s3"),
    ]
    window.presentation_view.workspace.load_presentation(pres)
    window.history.reset()
    window.set_modified(False)
    yield window
    window.set_modified(False)
    window.close()


def _settle(window: LecternWindow) -> None:
    QApplication.processEvents()
    QApplication.processEvents()
    window.history.flush()


def _ids(window: LecternWindow) -> list[str]:
    return [s.id for s in window.presentation_view.presentation.slides]


def _menu_ids(window: LecternWindow, key: str) -> list[str]:
    menu = window.menu_bar.menu_map[key]
    registry = window.action_registry
    found = []
    for act in menu.actions():
        if act.isSeparator() or not act.isVisible():
            continue
        for aid, mapped in window.menu_bar.action_map.items():
            if mapped is act:
                found.append(registry.resolve_id(aid))
    return found


def test_slide_commands_are_in_the_menus(win):
    assert "newSlide" in _menu_ids(win, "insert")
    assert "duplicateSlide" in _menu_ids(win, "insert")
    assert "deleteSlide" in _menu_ids(win, "edit")
    view = _menu_ids(win, "view")
    for aid in ("view_normal", "viewSorter", "viewNotesPage", "view_slideshow"):
        assert aid in view
    fmt = _menu_ids(win, "format")
    assert "slideDesign" in fmt
    assert "slideLayout" in fmt


def test_slide_menu_items_are_hidden_in_other_editors(qapp):
    from atboffice.ui.shell.quire_window import QuireWindow

    window = QuireWindow()
    try:
        for aid in ("newSlide", "duplicateSlide", "deleteSlide", "viewSorter", "slideDesign"):
            act = window.menu_bar.action_map.get(aid)
            assert act is None or not act.isVisible(), aid
    finally:
        window.set_modified(False)
        window.close()


def test_new_slide_inserts_after_current_with_its_layout_and_design(win):
    ws = win.presentation_view.workspace
    pres = win.presentation_view.presentation
    ws.set_current_slide_index(1)
    other = copy.deepcopy(pres.get_design_for_slide(pres.slides[0]))
    other.id = "other"
    pres.designs["other"] = other
    pres.slides[1].design_id = "other"
    edits: list[str] = []
    ws.content_edited.connect(edits.append)

    win.action_registry.trigger_action("newSlide")
    _settle(win)

    assert len(pres.slides) == 4
    new = pres.slides[2]
    assert new.id not in ("s1", "s2", "s3")
    assert new.layout == "twoContent"
    assert new.design_id == "other"
    assert ws.current_slide_index == 2
    assert edits, "New Slide must report content_edited"
    assert win.is_modified is True

    win.undo()
    _settle(win)
    assert _ids(win) == ["s1", "s2", "s3"]


def test_new_slide_after_title_slide_uses_title_and_text(win):
    ws = win.presentation_view.workspace
    ws.set_current_slide_index(0)
    win.action_registry.trigger_action("newSlide")
    _settle(win)
    pres = win.presentation_view.presentation
    assert pres.slides[1].layout == "text"
    assert ws.current_slide_index == 1


def test_duplicate_slide_from_menu_is_undoable(win):
    ws = win.presentation_view.workspace
    ws.set_current_slide_index(1)
    win.action_registry.trigger_action("duplicateSlide")
    _settle(win)
    pres = win.presentation_view.presentation
    assert len(pres.slides) == 4
    assert pres.slides[2].layout == "twoContent"
    assert pres.slides[2].id != "s2"
    assert ws.current_slide_index == 2

    win.undo()
    _settle(win)
    assert _ids(win) == ["s1", "s2", "s3"]


def test_delete_slide_from_menu_is_undoable(win):
    ws = win.presentation_view.workspace
    ws.set_current_slide_index(1)
    win.action_registry.trigger_action("deleteSlide")
    _settle(win)
    assert _ids(win) == ["s1", "s3"]
    assert ws.current_slide_index == 1
    assert win.is_modified is True

    win.undo()
    _settle(win)
    assert _ids(win) == ["s1", "s2", "s3"]


def test_delete_slide_keeps_the_last_slide(win):
    ws = win.presentation_view.workspace
    pres = win.presentation_view.presentation
    del pres.slides[1:]
    ws.load_presentation(pres)
    win.history.reset()
    win.set_modified(False)
    win.action_registry.trigger_action("deleteSlide")
    _settle(win)
    assert _ids(win) == ["s1"]


def test_view_menu_switches_views(win):
    reg = win.action_registry
    reg.trigger_action("viewSorter")
    assert win.presentation_view.view_mode == "sorter"
    reg.trigger_action("viewNotesPage")
    assert win.presentation_view.view_mode == "notes"
    reg.trigger_action("view_normal")
    assert win.presentation_view.view_mode == "normal"
    assert reg.get_action("view_normal").isChecked()


def test_view_slideshow_starts_the_show(win, monkeypatch):
    calls: list[bool] = []
    monkeypatch.setattr(
        win.presentation_view,
        "start_slideshow",
        lambda from_current=False, fullscreen=True: calls.append(from_current),
    )
    win.action_registry.trigger_action("view_slideshow")
    assert calls == [False]


def test_delete_slide_in_sorter_deletes_selection(win):
    win.set_view_mode("sorter")
    sorter = win.presentation_view.workspace.sorter_view
    sorter.set_selected_indices([0, 2])
    win.action_registry.trigger_action("deleteSlide")
    _settle(win)
    assert _ids(win) == ["s2"]
