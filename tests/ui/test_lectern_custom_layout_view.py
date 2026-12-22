# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Insert Layout and Insert Placeholder in Slide Master view, and the layout pane (#812)."""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication, QInputDialog

from atboffice.core.settings import AppSettings
from atboffice.core.window_manager import WindowManager
from atboffice.modules.presentation.io.pptx_reader import PptxReader
from atboffice.modules.presentation.io.pptx_writer import write_pptx
from atboffice.modules.presentation.models.shape import Shape
from atboffice.ui.shell import lectern_format_tools as tools
from atboffice.ui.shell.lectern_window import LecternWindow
from atboffice.ui.shell.start_center import StartCenterWindow
from atboffice.vfs.opc import SourcePackage


@pytest.fixture
def win(qapp: QApplication):
    AppSettings.reset_instance()
    WindowManager.reset_instance()
    window = LecternWindow()
    WindowManager.get_instance().register_window(window)
    window.show()
    qapp.processEvents()
    yield window
    window.set_modified(False)
    window.close()
    WindowManager.reset_instance()
    # Closed windows that stay around make every later style change slower.
    for widget in qapp.topLevelWidgets():
        if isinstance(widget, (LecternWindow, StartCenterWindow)):
            widget.deleteLater()


def layouts(win: LecternWindow) -> list:
    return win._current_design().layouts


def trigger(win: LecternWindow, aid: str) -> None:
    win.action_registry.trigger_action(aid)


def test_insert_layout_opens_the_master_view_on_the_new_layout(win: LecternWindow) -> None:
    trigger(win, "insertLayout")
    ws = win.presentation_view.workspace
    (layout,) = layouts(win)
    assert ws.view_mode == "master"
    assert ws.master_view.selected_layout() is layout
    assert ws.scene.slide is ws.master_view.master_slide is ws.master_slide
    texts = [ws.master_view.master_list.item(i).text() for i in range(3)]
    assert layout.name in texts[2]
    assert ws.master_view.master_list.currentRow() == 2
    # The thumbnail shows the prompts, not an empty page
    image = ws.master_view.master_list.item(2).icon().pixmap(140, 105).toImage()
    seen = {image.pixel(x, y) for x in range(image.width()) for y in range(image.height() // 3)}
    assert len(seen) > 3


def test_placeholders_need_a_custom_layout(win: LecternWindow) -> None:
    assert tools.insert_placeholder(win, "pic") is None
    assert not any(a.isEnabled() for a in tools.build_placeholder_menu(win).actions())
    trigger(win, "insertLayout")
    menu = tools.build_placeholder_menu(win)
    assert len(menu.actions()) == 7 and all(a.isEnabled() for a in menu.actions())
    menu.actions()[4].trigger()
    assert [f["type"] for f in layouts(win)[0].frames] == ["title", "pic"]
    selected = win.presentation_view.workspace.scene.selectedItems()
    assert [i.model.placeholder.type for i in selected] == ["pic"]


def test_canvas_edits_survive_the_next_command_and_leaving(win: LecternWindow) -> None:
    trigger(win, "insertLayout")
    tools.insert_placeholder(win, "body")
    ws = win.presentation_view.workspace
    ws.master_slide.shapes[1].x = 321.0
    ws.master_slide.shapes.append(Shape(id="logo", type="shape", name="Logo", w=20, h=20))
    tools.insert_placeholder(win, "tbl")
    layout = layouts(win)[0]
    assert layout.frames[1]["x"] == 321.0 and [s.name for s in layout.shapes] == ["Logo"]
    del ws.master_slide.shapes[0]  # the title, deleted on the canvas
    win.set_view_mode("normal")
    assert [f["type"] for f in layouts(win)[0].frames] == ["body", "tbl"]
    assert ws.scene.slide is ws.current_slide


def test_undo_in_master_view_keeps_showing_a_master(win: LecternWindow) -> None:
    trigger(win, "insertLayout")
    win.history.flush()
    win.history.service.undo()
    ws = win.presentation_view.workspace
    assert layouts(win) == []
    assert ws.master_view.master_kind == "slide"
    assert ws.scene.slide is ws.master_view.master_slide


def test_rename_and_delete_act_on_the_selected_layout(
    win: LecternWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    trigger(win, "insertLayout")
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("Fotos & Text", True))
    trigger(win, "renameMaster")
    assert layouts(win)[0].name == "Fotos & Text"
    key = layouts(win)[0].key
    win.set_view_mode("normal")
    win._on_apply_slide_layout(key)
    trigger(win, "viewMaster")
    ws = win.presentation_view.workspace
    ws.master_view.set_master_kind(key)
    trigger(win, "deleteTitleMaster")
    assert len(layouts(win)) == 1  # the slide uses it
    win.set_view_mode("normal")
    win._on_apply_slide_layout("text")
    trigger(win, "viewMaster")
    ws.master_view.set_master_kind(key)
    trigger(win, "deleteTitleMaster")
    assert layouts(win) == []
    assert ws.master_view.master_kind == "slide"


def test_layout_pane_lists_and_applies_custom_layouts(win: LecternWindow) -> None:
    win.open_slide_layout_pane()
    pane = win.slide_layout_pane
    built_in = len(pane.layout_cards)
    trigger(win, "insertLayout")
    tools.insert_placeholder(win, "chart")
    win.set_view_mode("normal")
    key = layouts(win)[0].key
    assert len(pane.layout_cards) == built_in + 1
    pane.layout_cards[key].click()
    slide = win.presentation_view.workspace.current_slide
    assert slide.layout == key
    assert "chart" in [s.placeholder.type for s in slide.shapes if s.placeholder]
    pane.retranslate_ui()
    pane.insert_slide_requested.emit(key)
    assert [s.layout for s in win.presentation.slides] == [key, key]


def test_a_loaded_deck_gets_the_layout_on_its_own_master(win: LecternWindow) -> None:
    data = write_pptx(win.presentation)
    win.presentation_view.load_presentation(PptxReader(SourcePackage.from_bytes(data)).read())
    trigger(win, "insertLayout")
    pres = win.presentation
    assert [c.name for c in pres.get_design_for_slide(pres.slides[0]).layouts]
    again = PptxReader(SourcePackage.from_bytes(write_pptx(pres))).read()
    assert len(again.get_design_for_slide(again.slides[0]).layouts) == 1


def test_ribbon_offers_the_controls(win: LecternWindow) -> None:
    for aid in ("insertLayout", "insertPlaceholder"):
        assert win.action_registry.get_action(aid) is not None


def test_a_dragged_placeholder_is_saved_and_undone_while_the_view_is_open(
    win: LecternWindow, qapp: QApplication
) -> None:
    trigger(win, "insertLayout")
    tools.insert_placeholder(win, "body")
    win.history.flush()
    qapp.processEvents()
    ws = win.presentation_view.workspace
    old = layouts(win)[0].frames[1]["x"]
    steps = win.history.service.stack.count()
    ws.master_slide.shapes[1].x = 321.0
    ws.content_edited.emit("canvas")  # what the canvas reports after a drag
    win.history.flush()
    assert layouts(win)[0].frames[1]["x"] == 321.0
    assert win.history.service.stack.count() == steps + 1
    win.history.service.undo()
    assert layouts(win)[0].frames[1]["x"] == old
    assert ws.master_slide.shapes[1].x == old


def test_a_command_in_normal_view_does_not_draw_the_masters(
    win: LecternWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    drawn = []
    view = win.presentation_view.workspace.master_view
    monkeypatch.setattr(type(view), "refresh_master_list", lambda self: drawn.append(1))
    win.run_command("lectern.slide.add", {"layout": "text"})
    assert drawn == []
