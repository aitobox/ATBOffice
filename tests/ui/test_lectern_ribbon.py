# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Tests for Issue #667: Lectern Home Slides/Font/Paragraph Ribbon and canvas context menu."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPointF
from PySide6.QtWidgets import QApplication, QInputDialog

from atboffice.core.settings import AppSettings
from atboffice.modules.presentation.models.text import Run
from atboffice.ui.shell.lectern_ribbon_actions import build_line_spacing_menu
from atboffice.ui.shell.lectern_window import LecternWindow


def _collect_spec_cmds(spec) -> set[str]:
    cmds: set[str] = set()

    def walk_items(items) -> None:
        for item in items:
            if isinstance(item, str):
                if item != "|":
                    cmds.add(item)
            else:
                if getattr(item, "cmd", ""):
                    cmds.add(item.cmd)
                if getattr(item, "row", None):
                    walk_items(item.row)

    for tab in spec.tabs:
        for grp in tab.groups:
            walk_items(grp.items)
    for cset in spec.contextual:
        for tab in cset.tabs:
            for grp in tab.groups:
                walk_items(grp.items)
    return cmds


@pytest.fixture(autouse=True)
def _reset_theme_settings():
    AppSettings.reset_instance()
    yield
    AppSettings.reset_instance()


def test_lectern_ribbon_home_and_promoted_actions(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    win = LecternWindow()
    try:
        win.set_theme("blue", style="ribbon")
        rb = win.ribbon_bar
        assert rb is not None

        expected_cmds = {
            "slideLayout",
            "resetSlide",
            "strikethrough",
            "changeCase",
            "clearFormats",
            "lineSpacing",
            "justify",
            "textDirection",
            "wa_spacing_normal",
            "wa_align_justify",
            "bringForward",
            "sendBackward",
        }
        all_cmds = _collect_spec_cmds(rb.spec)
        missing = expected_cmds - all_cmds
        assert not missing, f"Commands missing from Lectern Ribbon: {sorted(missing)}"
        for cmd in expected_cmds:
            assert not rb.resolve_icon(cmd).isNull(), f"Missing Ribbon icon for {cmd}"

        # Select first shape with text on current slide
        ws = win.presentation_view.workspace
        scene = ws.scene
        items = [it for it in scene.items() if getattr(it, "model", None) is not None]
        assert items
        shape_item = items[0]
        scene.clearSelection()
        shape_item.setSelected(True)
        shape = shape_item.model
        assert shape.text is not None and shape.text.paragraphs
        if not shape.text.paragraphs[0].runs:
            shape.text.paragraphs[0].runs.append(Run(text="Hello World"))
        else:
            shape.text.paragraphs[0].runs[0].text = "Hello World"

        # Strikethrough
        win.action_registry.trigger_action("strikethrough")
        assert shape.text.paragraphs[0].runs[0].strike is True
        assert win.action_registry.get_action("strikethrough").isChecked() is True

        # Justify
        win.action_registry.trigger_action("justify")
        assert shape.text.paragraphs[0].props.get("algn") == "just"
        assert win.action_registry.get_action("justify").isChecked() is True

        # Change Case
        monkeypatch.setattr(QInputDialog, "getItem", lambda *a, **kw: ("全部大写", True))
        win.action_registry.trigger_action("changeCase")
        assert shape.text.paragraphs[0].runs[0].text == "HELLO WORLD"

        # Line spacing
        spacing = build_line_spacing_menu(win)
        next(a for a in spacing.actions() if a.text() == "1.5").trigger()
        assert shape.text.paragraphs[0].props.get("lnSpc") == {"pct": 150.0}

        # Text direction
        before_vert = shape.text.vert
        win.action_registry.trigger_action("textDirection")
        assert shape.text.vert != before_vert

        # Clear formats
        shape.text.paragraphs[0].runs[0].bold = True
        win.action_registry.trigger_action("clearFormats")
        assert shape.text.paragraphs[0].runs[0].bold is False
        assert shape.text.paragraphs[0].runs[0].strike is False

        # Reset slide reapplies layout
        called_layouts: list[str] = []
        monkeypatch.setattr(
            win, "_on_reapply_master_layout", lambda key: called_layouts.append(key)
        )
        win.action_registry.trigger_action("resetSlide")
        assert called_layouts

        # Canvas context menu on empty slide exposes New Slide, Duplicate, Slide Layout, Reset
        menu = ws.canvas_view.build_context_menu(QPointF(5.0, 5.0))
        texts = [a.text() for a in menu.actions() if not a.isSeparator()]
        assert any("新建幻灯片" in t or "New Slide" in t for t in texts)
        assert any("重置" in t or "Reset" in t for t in texts)
    finally:
        win.close()


# ----------------------------------------------------------------------------
# Issue #727: PowerPoint 2010 Ribbon controls Lectern lacked
# ----------------------------------------------------------------------------

_PARITY_727 = {
    "actionSettings",
    "arrangeMenu",
    "shapeEffects",
    "textColumnsMenu",
    "alignTextMenu",
    "alignDistributed",
    "convertToSmartArt",
    "formatBackground",
    "slideshow_use_timings",
    "slideshow_presenter_view",
    "window_arrange_all",
    "window_cascade",
    "window_switch",
}


def _text_shape_selected(win: LecternWindow):
    from atboffice.modules.presentation.models.shape import Fill, Line, Shape
    from atboffice.modules.presentation.models.text import Paragraph, TextBody, TextRun

    ws = win.presentation_view.workspace
    shape = Shape(
        id="tb727", type="text", x=60, y=60, w=300, h=120, fill=Fill.none(), line=Line.none()
    )
    shape.text = TextBody(
        paragraphs=[
            Paragraph(runs=[TextRun(text="Alpha")]),
            Paragraph(runs=[TextRun(text="Beta")], level=1),
        ]
    )
    ws.current_slide.shapes.append(shape)
    ws.scene.load_slide(ws.current_slide)
    win.ensure_session()
    ws.scene.clearSelection()
    ws.scene.get_shape_item("tb727").setSelected(True)
    return shape


def _find(win: LecternWindow, sid: str):
    return next(
        (sh for sh in win.presentation_view.workspace.current_slide.shapes if sh.id == sid), None
    )


def test_parity_727_controls_are_on_the_ribbon_with_handlers(qapp: QApplication) -> None:
    win = LecternWindow()
    try:
        cmds = _collect_spec_cmds(win.build_ribbon_spec())
        assert _PARITY_727 <= cmds, _PARITY_727 - cmds
        for aid in _PARITY_727:
            assert win.action_registry.has_command(aid), aid
            assert win.action_registry.get_action(aid).isVisible(), aid
        win.set_theme("blue", style="ribbon")
        assert win.ribbon_bar is not None
    finally:
        win.setWindowModified(False)
        win.close()


def test_align_text_columns_and_distributed_edit_the_selected_box(qapp: QApplication) -> None:
    from atboffice.ui.shell.lectern_ribbon_actions import (
        build_align_text_menu,
        build_columns_menu,
    )

    win = LecternWindow()
    try:
        _text_shape_selected(win)
        menu = build_align_text_menu(win)
        next(a for a in menu.actions() if a.text() == "中部对齐").trigger()
        assert _find(win, "tb727").text.anchor == "ctr"
        menu = build_columns_menu(win)
        next(a for a in menu.actions() if a.text() == "两栏").trigger()
        assert _find(win, "tb727").text.cols == 2
        assert build_columns_menu(win).actions()[1].isChecked()

        win.presentation_view.workspace.scene.get_shape_item("tb727").setSelected(True)
        win.action_registry.trigger_action("alignDistributed")
        assert all(p.props.get("algn") == "dist" for p in _find(win, "tb727").text.paragraphs)

        win.undo_service().undo()
        assert _find(win, "tb727").text.paragraphs[0].props.get("algn") != "dist"
    finally:
        win.setWindowModified(False)
        win.close()


def test_convert_to_smartart_replaces_the_text_box(qapp: QApplication) -> None:
    win = LecternWindow()
    try:
        _text_shape_selected(win)
        win.action_registry.trigger_action("convertToSmartArt")
        slide = win.presentation_view.workspace.current_slide
        assert _find(win, "tb727") is None
        diagram = next(sh for sh in slide.shapes if isinstance(sh.sa, dict))
        assert [it["text"] for it in diagram.sa["items"]] == ["Alpha"]
        assert diagram.sa["items"][0]["kids"][0]["text"] == "Beta"
    finally:
        win.setWindowModified(False)
        win.close()


def test_without_a_text_box_the_paragraph_commands_say_so(qapp: QApplication) -> None:
    win = LecternWindow()
    try:
        win.presentation_view.workspace.scene.clearSelection()
        messages: list[str] = []
        win.show_status_message = lambda msg, timeout=None: messages.append(msg)
        win.action_registry.trigger_action("convertToSmartArt")
        assert messages and "文本框" in messages[0]
    finally:
        win.setWindowModified(False)
        win.close()


def test_use_timings_and_presenter_view_toggle_the_show(qapp: QApplication) -> None:
    win = LecternWindow()
    try:
        show = win.presentation_view.presentation.show
        reg = win.action_registry
        assert reg.is_checked("slideshow_use_timings") is show.use_timings
        reg.trigger_action("slideshow_use_timings")
        assert win.presentation_view.presentation.show.use_timings is False
        assert reg.is_checked("slideshow_use_timings") is False
        reg.trigger_action("slideshow_presenter_view")
        assert win.presentation_view.presentation.show.presenter_view is True
        assert reg.is_checked("slideshow_presenter_view") is True
    finally:
        win.setWindowModified(False)
        win.close()


def test_presenter_view_opens_with_the_show(qapp: QApplication) -> None:
    win = LecternWindow()
    try:
        ws = win.presentation_view.workspace
        ws.presentation.show.presenter_view = True
        show = ws.start_slideshow(fullscreen=False)
        assert show is not None
        assert show._presenter_console is not None
        show._presenter_console.close()
        show.close()
    finally:
        win.setWindowModified(False)
        win.close()


def test_arrange_all_cascade_and_switch_windows(qapp: QApplication) -> None:
    from atboffice.ui.shell.lectern_ribbon_actions import (
        arrange_windows,
        build_switch_windows_menu,
    )

    a, b = LecternWindow(), LecternWindow()
    try:
        a.show()
        b.show()
        moved = arrange_windows(a, cascade=False)
        assert a in moved and b in moved
        assert a.geometry().x() != b.geometry().x()
        arrange_windows(a, cascade=True)
        menu = build_switch_windows_menu(a)
        titles = [act for act in menu.actions() if act.isCheckable()]
        assert len(titles) >= 2
        assert sum(act.isChecked() for act in titles) == 1
    finally:
        for w in (a, b):
            w.setWindowModified(False)
            w.close()
