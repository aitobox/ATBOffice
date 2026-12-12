# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#613: Zoom, clipboard and Insert commands act on the active Lectern view."""

from __future__ import annotations

import pytest

from atboffice.ui.shell.lectern_window import LecternWindow


@pytest.fixture
def win(qapp):
    window = LecternWindow()
    window.resize(1200, 800)
    window.show()
    pres = window.presentation
    while len(pres.slides) < 3:
        pres.add_slide("text")
    ws = window.presentation_view.workspace
    ws._refresh_thumbnails()
    window.set_modified(False)
    yield window
    window.set_modified(False)
    window.close()


def _trigger(window: LecternWindow, action_id: str) -> None:
    action = window.action_registry.get_action(action_id)
    assert action is not None, action_id
    action.trigger()


def test_view_zoom_in_out_and_actual_size_change_canvas_zoom(win):
    canvas = win.presentation_view.workspace.canvas_view
    canvas.set_zoom(0.5, auto_fit=False)
    _trigger(win, "view_zoom_in")
    assert canvas.zoom == pytest.approx(0.625)
    _trigger(win, "view_zoom_out")
    assert canvas.zoom == pytest.approx(0.5)
    _trigger(win, "view_zoom_reset")
    assert canvas.zoom == pytest.approx(1.0)


def test_zoom_in_slide_sorter_changes_sorter_zoom(win):
    win.set_view_mode("sorter")
    sorter = win.presentation_view.workspace.sorter_view
    before = sorter.zoom
    win.zoom_in()
    assert sorter.zoom > before
    win.zoom_reset()
    assert sorter.zoom == pytest.approx(sorter.DEFAULT_ZOOM)


def test_copy_paste_in_slide_sorter_duplicates_slides(win):
    pres = win.presentation
    win.set_view_mode("sorter")
    sorter = win.presentation_view.workspace.sorter_view
    sorter.select_slide(0)
    sorter.setFocus()
    _trigger(win, "edit_copy")
    _trigger(win, "edit_paste")
    assert len(pres.slides) == 4
    assert win.is_modified is True


def test_cut_in_slides_pane_removes_current_slide(win):
    pres = win.presentation
    ws = win.presentation_view.workspace
    ws.set_current_slide_index(1)
    victim = pres.slides[1]
    ws.thumbnail_list.setFocus()
    win.cut()
    assert victim not in pres.slides and len(pres.slides) == 2
    win.paste()
    assert len(pres.slides) == 3
    assert ws.thumbnail_list.count() == 3


def test_copy_in_normal_canvas_still_copies_shapes(win, monkeypatch):
    canvas = win.presentation_view.workspace.canvas_view
    calls: list[str] = []
    monkeypatch.setattr(canvas, "copy", lambda: calls.append("copy"))
    canvas.setFocus()
    win.presentation_view.copy()
    assert calls == ["copy"]


def test_insert_in_sorter_switches_to_normal(win, monkeypatch):
    win.set_view_mode("sorter")
    seen: list[str] = []
    spec = win.action_registry.get_spec("insertTable")
    assert spec is not None
    monkeypatch.setattr(win, "insert_table", lambda *a, **k: seen.append("t"))
    # Rebind so the router wraps the patched method, as at startup.
    win.action_registry.set_handler("insertTable", win.insert_table)
    win._route_insert_commands_to_canvas()
    _trigger(win, "insertTable")
    assert win.presentation_view.view_mode == "normal"
    assert seen == ["t"]


def test_notes_page_navigation_loads_slide(win):
    ws = win.presentation_view.workspace
    win.set_view_mode("notes")
    ws.notes_view.set_current_slide_index(2)
    assert ws.current_slide_index == 2
    assert ws.scene.slide is win.presentation.slides[2]
    win.set_view_mode("normal")
    assert ws.scene.slide is win.presentation.slides[2]
