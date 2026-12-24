# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""PowerPoint R1 parity controls in the Lectern window (#805-#808, #812, #813)."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QAccessible, QImage, QKeyEvent
from PySide6.QtWidgets import QApplication, QDialog, QInputDialog, QMenu

from atboffice.core.settings import AppSettings
from atboffice.core.window_manager import WindowManager
from atboffice.modules.presentation.io.pptx_writer import write_pptx
from atboffice.modules.presentation.models.media_item import MediaItem
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.models.slide import Animation
from atboffice.modules.presentation.models.text import Paragraph, TextBody, TextRun
from atboffice.modules.presentation.options import lectern_options
from atboffice.modules.presentation.slideshow.narration import add_narration, clear_narration
from atboffice.modules.presentation.slideshow.slideshow_view import SlideShowView
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from atboffice.ui.components.ribbon_accessibility import RibbonTabButton
from atboffice.ui.shell import lectern_deck_tools as deck_tools
from atboffice.ui.shell import lectern_format_tools as format_tools
from atboffice.ui.shell import lectern_review_tools as review_tools
from atboffice.ui.shell.lectern_window import LecternWindow
from atboffice.ui.shell.lectern_window_ops import new_window

#: PowerPoint 2010 control name -> Lectern command, by issue.
P0_CONTROLS = {
    "home": {"sectionMenu"},
    "design": {"themeEffects"},
    "slideShow": {
        "customShows",
        "recordFromBeginning",
        "slideshow_media_controls",
        "showResolution",
        "showOnMonitor",
    },
    "view": {"gridSettings", "newWindow", "moveSplit"},
}
MORE_CONTROLS = {
    "animations": {"animAdd", "animTrigger", "animationPainter", "animMoveEarlier"},
    "review": {"showMarkup", "commentEdit", "commentNext", "toTraditional", "compareDeck"},
    "pictureFormat": {
        "picRemoveBackground",
        "picCorrections",
        "picArtistic",
        "picCompress",
        "picChange",
        "picQuickStyles",
        "picBorder",
        "picEffects",
        "picLayout",
        "selectionPane",
        "sizeAndPosition",
    },
    "drawingFormat": {"shapeQuickStyles", "textFill", "textOutline", "textEffects"},
    "masterTab": {
        "slideDesign",
        "slideColorSchemes",
        "themeFonts",
        "themeEffects",
        "pageSetup",
        "insertLayout",
        "insertPlaceholder",
    },
}


@pytest.fixture
def win(qapp: QApplication):
    AppSettings.reset_instance()
    WindowManager.reset_instance()  # closing its last window would open a Start Center
    window = LecternWindow()
    WindowManager.get_instance().register_window(window)
    window.show()
    qapp.processEvents()
    yield window
    for other in list(window.history.windows):
        other.set_modified(False)
        other.close()
    window.close()
    WindowManager.reset_instance()
    # Closed windows that stay around make every later style change slower.
    for widget in qapp.topLevelWidgets():
        if isinstance(widget, (LecternWindow, SlideShowView)):
            widget.deleteLater()
    qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    qapp.processEvents()
    AppSettings.reset_instance()


def _commands(tab) -> set[str]:
    found: set[str] = set()

    def walk(items) -> None:
        for item in items:
            if isinstance(item, str):
                found.add(item)
            else:
                found.add(item.cmd or "")
                walk(item.row or ())

    for group in tab.groups:
        walk(group.items)
    return found


def _add(win: LecternWindow, *shapes: Shape) -> None:
    ws = win.presentation_view.workspace
    ws.current_slide.shapes = list(shapes)
    ws.refresh_from_model()
    win.history.reset()


def _select(win: LecternWindow, *ids: str) -> None:
    scene = win.presentation_view.workspace.scene
    scene.clearSelection()
    for sid in ids:
        scene.get_shape_item(sid).setSelected(True)


def _trigger(menu, text: str) -> None:
    next(a for a in menu.actions() if a.text() == text).trigger()


def _text_shape(sid: str, text: str) -> Shape:
    body = TextBody(paragraphs=[Paragraph(runs=[TextRun(text=text)])])
    return Shape(id=sid, name=sid, type="text", x=20, y=20, w=200, h=60, text=body)


# -- the ribbon ------------------------------------------------------------------------


@pytest.mark.parametrize("wanted", [P0_CONTROLS, MORE_CONTROLS])
def test_ribbon_offers_the_controls_and_each_has_a_handler(win, wanted) -> None:
    spec = win.build_ribbon_spec()
    tabs = {t.tab_id: t for t in spec.tabs}
    tabs.update({t.tab_id: t for ctx in spec.contextual for t in ctx.tabs})
    for tab_id, commands in wanted.items():
        missing = commands - _commands(tabs[tab_id])
        assert not missing, f"{tab_id}: {sorted(missing)}"
        for command in commands:
            assert win.action_registry.has_command(command), command
    assert "saveAndSend" in spec.file_actions


def test_ribbon_tabs_are_tabs_to_screen_readers(win, qapp) -> None:
    win.set_theme("blue", style="ribbon")
    qapp.processEvents()
    tabs = win.ribbon_bar.findChildren(RibbonTabButton)
    assert len(tabs) >= 8
    for tab in tabs:
        iface = QAccessible.queryAccessibleInterface(tab)
        assert iface.role() == QAccessible.Role.PageTab
        assert tab.automation_id.startswith("RibbonTab_")


def test_save_and_send_lists_real_commands(win) -> None:
    menu = win.action_registry.get_action("saveAndSend").menu()
    texts = [a.text() for a in menu.actions()]
    assert len(texts) == len(deck_tools.SAVE_AND_SEND_ITEMS)


# -- sections and effects --------------------------------------------------------------


def test_section_menu_edits_and_labels_the_slides_pane(win, monkeypatch) -> None:
    win.add_new_slide()
    win.add_new_slide()
    win.presentation_view.workspace.set_current_slide_index(1)
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("Results", True))
    deck_tools.add_section(win)
    assert [s.name for s in win.presentation.sections] == ["Default Section", "Results"]
    assert win.thumbnail_list.item(1).text() == "2  Results"
    menu = deck_tools.build_section_menu(win)
    assert "Results (2)" in [a.text() for a in menu.actions()]
    win.presentation_view.workspace.set_current_slide_index(2)
    deck_tools.go_to_section(win, 1)
    assert win.presentation_view.workspace.current_slide_index == 1
    deck_tools.remove_section(win, everything=True)
    assert win.presentation.sections == [] and win.thumbnail_list.item(1).text() == "2"


def test_effects_menu_checks_the_set_in_use(win) -> None:
    menu = deck_tools.build_effects_menu(win)
    assert [a.isChecked() for a in menu.actions()].index(True) == 0
    menu.actions()[2].trigger()
    checks = [a.isChecked() for a in deck_tools.build_effects_menu(win).actions()]
    assert checks.index(True) == 2 and sum(checks) == 1


# -- view ------------------------------------------------------------------------------


def test_grid_settings_are_saved_and_applied(win, monkeypatch) -> None:
    from atboffice.modules.presentation.dialogs.grid_settings_dialog import GridSettingsDialog

    def accept(self) -> QDialog.DialogCode:
        self.spacing.setValue(1.0)
        self.checks["snap_to_grid"].setChecked(True)
        self.checks["show_grid"].setChecked(True)
        self.checks["show_guides"].setChecked(True)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(GridSettingsDialog, "exec", accept)
    assert deck_tools.open_grid_settings(win)
    scene = win.presentation_view.workspace.scene
    assert scene.grid_spacing == pytest.approx(72 / 2.54, abs=0.01)
    assert scene.snap_to_grid and scene.show_grid and scene.show_guides
    assert lectern_options()["snap_to_grid"] is True
    monkeypatch.setattr(GridSettingsDialog, "exec", lambda self: QDialog.DialogCode.Rejected)
    assert not deck_tools.open_grid_settings(win)


def test_new_window_shares_the_deck_and_its_history(win, qapp) -> None:
    other = new_window(win)
    assert other.presentation is win.presentation
    assert ":1 " in win.windowTitle() and ":2 " in other.windowTitle()

    other.add_new_slide()
    qapp.processEvents()
    assert win.thumbnail_list.count() == 2 and win.is_modified
    win.action_registry.trigger_action("undo")
    qapp.processEvents()
    assert other.presentation is win.presentation
    assert len(other.presentation.slides) == other.thumbnail_list.count() == 1

    # Closing one asks nothing and leaves the other with the deck and its history.
    other.add_new_slide()
    qapp.processEvents()
    assert win.maybe_save_prompt()
    win.close()
    qapp.processEvents()
    assert ":" not in other.windowTitle().split("—")[0]
    assert len(other.presentation.slides) == 2
    other.action_registry.trigger_action("undo")
    qapp.processEvents()
    assert len(other.presentation.slides) == 1
    other.set_modified(False)
    other.close()


def test_opening_a_file_leaves_the_other_window_alone(win, qapp, tmp_path) -> None:
    other = new_window(win)
    win.add_new_slide()
    qapp.processEvents()
    path = tmp_path / "deck.pptx"
    path.write_bytes(write_pptx(type(win.presentation).create_new()))
    assert other.open_file(path)
    qapp.processEvents()
    assert other.presentation is not win.presentation
    assert win.is_modified and win.current_file_path is None and len(win.presentation.slides) == 2
    assert other.history is not win.history
    win.action_registry.trigger_action("undo")
    qapp.processEvents()
    assert len(win.presentation.slides) == 1 and other.current_file_path == path.resolve()
    other.set_modified(False)
    other.close()


def test_saving_marks_every_window_on_the_deck_saved(win, qapp, tmp_path) -> None:
    other = new_window(win)
    other.add_new_slide()
    qapp.processEvents()
    path = tmp_path / "saved.pptx"
    assert other.save_file(path) if hasattr(other, "save_file") else other.do_save(path)
    other.current_file_path = path
    other.set_modified(False)
    assert not win.is_modified and win.current_file_path == path
    other.close()


def _press(key: Qt.Key) -> QKeyEvent:
    return QKeyEvent(QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier)


def test_move_split_with_the_arrow_keys(win, qapp) -> None:
    ws = win.presentation_view.workspace
    before = ws.center_splitter.sizes()
    mover = deck_tools.move_split(win)
    assert mover.eventFilter(win, _press(Qt.Key.Key_Up))
    assert ws.center_splitter.sizes()[0] < before[0]
    mover.eventFilter(win, _press(Qt.Key.Key_Escape))
    assert ws.center_splitter.sizes() == before and not mover.active
    mover = deck_tools.move_split(win)
    mover.eventFilter(win, _press(Qt.Key.Key_Up))
    mover.eventFilter(win, _press(Qt.Key.Key_Return))
    assert ws.center_splitter.sizes()[0] < before[0] and not mover.active


# -- slide show ------------------------------------------------------------------------


def _show(win: LecternWindow, start: int = 0) -> SlideShowView:
    return SlideShowView(win.presentation, start_slide_index=start, fullscreen=False)


def test_custom_show_order_and_resolution(win) -> None:
    for _ in range(3):
        win.add_new_slide()
    win.run_command("lectern.custom_show.set", {"name": "S", "slides": [3, 1]})
    deck_tools.set_show_option(win, custom_show="S", resolution="1920x1080")
    show = _show(win)
    try:
        assert show.order == [3, 1] and show.current_slide_index == 3
        assert show.render_size == (1920, 1080)
        assert show._img_curr.width() == 1920
    finally:
        show.end_show(prompt_ink=False)
        show.close()


def test_running_a_custom_show_does_not_change_set_up_show(win, monkeypatch) -> None:
    win.run_command("lectern.custom_show.set", {"name": "S", "slides": [0]})
    seen = []
    monkeypatch.setattr(
        win, "start_slideshow", lambda: seen.append(win.presentation.show.custom_show)
    )
    deck_tools.build_custom_show_menu(win).actions()[0].trigger()
    assert seen == ["S"] and win.presentation.show.custom_show == ""


def test_media_controls_can_be_hidden_in_the_show(win) -> None:
    item = MediaItem(media_type="video", media_path="ppt/media/v.mp4", media_bytes=b"x")
    clip = Shape(id="v", type="image", x=100, y=100, w=300, h=200, media_item=item)
    _add(win, clip)
    pres = win.presentation

    def bar() -> int:
        img: QImage = render_slide_high_fidelity(pres.slides[0], pres, 960, 540)
        return img.pixelColor(QPointF(390, 296).toPoint()).lightness()

    assert win.action_registry.get_action("slideshow_media_controls").isChecked()
    shown = bar()
    win.action_registry.trigger_action("slideshow_media_controls")
    assert not pres.show.show_media_controls
    assert not win.action_registry.get_action("slideshow_media_controls").isChecked()
    assert bar() != shown


def test_click_on_a_trigger_plays_its_effect_only(win) -> None:
    button = Shape(id="btn", x=10, y=10, w=100, h=50)
    box = Shape(id="box", x=300, y=300, w=100, h=50)
    _add(win, button, box)
    win.presentation.slides[0].animations = [
        Animation(id="a", sid="box", eff="fade", dur=10, trigger_sid="btn")
    ]
    show = _show(win)
    try:
        assert show._frame_states["box"].visible is False
        assert not show._play_trigger_at((350.0, 320.0))
        assert show._play_trigger_at((20.0, 20.0))
        show._anim_player.finish_now()
        assert show._frame_states["box"].visible is True
        assert show._anim_step_idx == 0
    finally:
        show.end_show(prompt_ink=False)
        show.close()


def test_recording_without_a_microphone_keeps_timings_only(win, monkeypatch) -> None:
    from atboffice.modules.presentation.slideshow import narration

    monkeypatch.setattr(narration, "microphone_available", lambda: False)
    dialog = deck_tools.RecordShowDialog(win, False)
    assert dialog.timings.isChecked() and not dialog.narration.isEnabled()
    monkeypatch.setattr(deck_tools.RecordShowDialog, "exec", lambda s: QDialog.DialogCode.Accepted)
    timer = deck_tools.record_show(win)
    timer.ask_keep = lambda _ms: True
    timer.show_view.end_show(prompt_ink=False)
    timer.finish()
    assert win.presentation.slides[0].transition.after is not None
    deck_tools.clear_recording(win, "timings", True)
    assert win.presentation.slides[0].transition.after is None


def test_narration_replaces_an_earlier_take(win) -> None:
    pres = win.presentation
    count = len(pres.slides[0].shapes)
    add_narration(pres, 0, b"one")
    shape = add_narration(pres, 0, b"two")
    assert len(pres.slides[0].shapes) == count + 1
    assert shape.media_item.playback.auto_play
    assert pres.props["_media_map"][shape.media] == b"two"
    assert clear_narration(pres, [0]) == 1 and len(pres.slides[0].shapes) == count


# -- status bar ------------------------------------------------------------------------


def test_status_bar_shows_spelling_and_language(win) -> None:
    status = win.proofing_status
    _add(win, _text_shape("t", "correct words"))
    status.check()
    assert status.spelling.text() == "拼写检查 无错误"
    _add(win, _text_shape("t", "wrnog wrods"))
    status.check()
    assert status.spelling.text() == "拼写检查 有错误"
    shape = win.presentation.slides[0].shapes[0]
    shape.text.paragraphs[0].runs[0].lang = "zh-CN"
    status.refresh()
    assert status.language.text() == "中文(中国)"


# -- picture and drawing tools -----------------------------------------------------------


def test_quick_style_and_text_menus_act_on_the_selection(win) -> None:
    _add(win, _text_shape("a", "x"), _text_shape("b", "y"))
    _select(win, "a")
    _trigger(format_tools.build_shape_styles_menu(win), "彩色填充 - 蓝色")
    a, b = win.presentation.slides[0].shapes
    assert a.fill.color == "#4F81BD" and b.fill.color != "#4F81BD"
    assert [s.id for s in win.lectern_commands.selected_shapes()] == ["a"]
    _trigger(format_tools.build_text_fill_menu(win), "红色")
    assert win.presentation.slides[0].shapes[0].text.paragraphs[0].runs[0].color == "#C00000"


def test_menus_without_a_selection_change_nothing(win) -> None:
    _add(win, _text_shape("a", "x"))
    _select(win)
    before = win.presentation.slides[0].to_dict()
    for build in (format_tools.build_shape_styles_menu, format_tools.build_effects_menu):
        build(win).actions()[1].trigger()
    assert win.presentation.slides[0].to_dict() == before


def test_size_box_follows_and_sets_the_selected_shape(win, qapp) -> None:
    _add(win, Shape(id="a", x=0, y=0, w=144.0, h=72.0))
    spin = format_tools.size_box(win, "w")(win)
    assert not spin.isEnabled()
    _select(win, "a")
    assert spin.isEnabled() and spin.value() == pytest.approx(5.08)
    spin.setValue(2.54)
    shape = win.presentation.slides[0].shapes[0]
    assert (shape.w, shape.h) == (pytest.approx(72.0), 72.0)


def test_selection_pane_hides_renames_and_reorders(win, monkeypatch) -> None:
    _add(win, Shape(id="a", name="A"), Shape(id="b", name="B"))
    pane = format_tools.show_selection_pane(win)
    assert [pane.list.item(i).text() for i in range(2)] == ["B", "A"]
    pane.list.item(0).setCheckState(Qt.CheckState.Unchecked)
    scene = win.presentation_view.workspace.scene
    assert win.presentation.slides[0].find_shape("b").hidden
    assert not scene.get_shape_item("b").isVisible()
    pane.set_all_visible(True)
    assert scene.get_shape_item("b").isVisible()
    pane.list.setCurrentRow(1)
    pane.reorder("forward")
    assert [s.id for s in win.presentation.slides[0].shapes] == ["b", "a"]
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("Logo", True))
    pane.rename()
    assert win.presentation.slides[0].find_shape("a").name == "Logo"
    pane.close()


# -- animations --------------------------------------------------------------------------


def test_animation_painter_copies_to_the_next_object(win, qapp) -> None:
    _add(win, Shape(id="a"), Shape(id="b", x=300))
    win.presentation.slides[0].animations = [
        Animation(id="x", sid="a", cls="emph", eff="spin", dur=900, amount=180.0)
    ]
    _select(win, "a")
    win.action_registry.trigger_action("animationPainter")
    assert win.action_registry.get_action("animationPainter").isChecked()
    _select(win, "b")
    qapp.processEvents()
    copied = [a for a in win.presentation.slides[0].animations if a.sid == "b"]
    assert [(a.cls, a.eff, a.dur, a.amount) for a in copied] == [("emph", "spin", 900, 180.0)]
    assert not win.action_registry.get_action("animationPainter").isChecked()


def test_add_reorder_and_trigger_animations(win) -> None:
    _add(win, Shape(id="a", name="A"), Shape(id="b", name="B", x=300))
    _select(win, "a")
    format_tools.add_animation(win, "entr", "fade")
    _select(win, "b")
    format_tools.add_animation(win, "entr", "zoom")
    format_tools.move_animation(win, -1)
    assert [a.sid for a in win.presentation.slides[0].animations] == ["b", "a"]
    assert format_tools.move_animation(win, -1) is None
    menu = format_tools.build_trigger_menu(win)
    _trigger(menu.findChildren(QMenu)[0], "A")
    assert win.presentation.slides[0].animations[0].trigger_sid == "a"


# -- review ------------------------------------------------------------------------------


def test_show_markup_hides_the_comment_markers(win) -> None:
    win.run_command("lectern.comment.add", {"slide": 0, "text": "hi"})
    scene = win.presentation_view.workspace.scene
    (marker,) = scene.get_comment_markers()
    assert marker.isVisible()
    win.action_registry.trigger_action("showMarkup")
    assert not scene.get_comment_markers()[0].isVisible()
    win.presentation_view.workspace.refresh_from_model()
    assert not scene.get_comment_markers()[0].isVisible()


def test_compare_accept_reject_and_undo(win, qapp, tmp_path) -> None:
    _add(win, _text_shape("a", "one"), _text_shape("b", "two"))
    path = tmp_path / "theirs.pptx"
    path.write_bytes(write_pptx(win.presentation))
    win.open_file(path)
    theirs = tmp_path / "changed.pptx"
    pres = win.presentation
    pres.slides[0].shapes[0].text.paragraphs[0].runs[0].text = "ONE"
    pres.slides[0].shapes[1].text.paragraphs[0].runs[0].text = "TWO"
    theirs.write_bytes(write_pptx(pres))
    win.set_modified(False)
    win.open_file(path)
    accept = win.action_registry.get_action("revAccept")
    assert not accept.isEnabled()

    pane = review_tools.compare_with(win, str(theirs))
    assert len(pane.changes) == 2 and accept.isEnabled()
    pane.accept_current()
    pane.reject_current()
    qapp.processEvents()
    assert [s.text.plain_text for s in win.presentation.slides[0].shapes] == ["ONE", "two"]
    assert not pane.changes and not accept.isEnabled() and win.is_modified
    win.action_registry.trigger_action("undo")
    qapp.processEvents()
    assert [s.text.plain_text for s in win.presentation.slides[0].shapes] == ["one", "two"]
    assert review_tools.revisions(win) is pane
    pane.close()
    assert review_tools.revisions(win) is None

    pane = review_tools.compare_with(win, str(theirs))
    pane.btn_reject_all.click()
    qapp.processEvents()
    assert [s.text.plain_text for s in win.presentation.slides[0].shapes] == ["one", "two"]
    assert not pane.changes and not accept.isEnabled()
    pane.close()
    assert review_tools.compare_with(win, str(path)) is None


def test_compare_with_a_broken_file_says_so(win, tmp_path, monkeypatch) -> None:
    from PySide6.QtWidgets import QMessageBox

    said = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: said.append(a[-1]))
    bad = tmp_path / "bad.pptx"
    bad.write_bytes(b"not a deck")
    assert review_tools.compare_with(win, str(bad)) is None
    assert said and "bad.pptx" in said[0]
