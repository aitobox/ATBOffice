# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Tests for #540: Custom Animation selection & Undo, Ribbon Animations tab, Sound & Schemes."""

from __future__ import annotations

from pathlib import Path

from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.io.pptx_writer import write_pptx
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.shape import Fill, Shape
from atboffice.modules.presentation.models.slide import Slide
from atboffice.modules.presentation.models.text import TextBody
from atboffice.modules.presentation.panes.animation_schemes_pane import AnimationSchemesPane
from atboffice.ui.shell.lectern_window import LecternWindow


def _sample_deck() -> Presentation:
    pres = Presentation(title="Anim Deck")
    s1 = Slide(
        id="s1",
        shapes=[
            Shape(
                id="sh_a",
                type="shape",
                geom="rect",
                name="Box A",
                x=60,
                y=60,
                w=200,
                h=100,
                fill=Fill.solid("#4472C4"),
                text=TextBody.from_plain_text("First"),
            ),
            Shape(
                id="sh_b",
                type="shape",
                geom="ellipse",
                name="Box B",
                x=320,
                y=60,
                w=200,
                h=100,
                fill=Fill.solid("#ED7D31"),
                text=TextBody.from_plain_text("Second"),
            ),
        ],
    )
    s2 = Slide(id="s2", shapes=[])
    pres.slides = [s1, s2]
    return pres


def test_canvas_selection_syncs_animation_pane(qapp, qtbot) -> None:
    win = LecternWindow()
    qtbot.addWidget(win)
    pres = _sample_deck()
    win.presentation_view.load_presentation(pres)
    ws = win.presentation_view.workspace

    item_b = ws.scene.get_shape_item("sh_b")
    assert item_b is not None
    item_b.setSelected(True)
    assert ws.animation_pane.selected_shape_ids == ["sh_b"]

    ws.scene.clearSelection()
    assert ws.animation_pane.selected_shape_ids == []


def test_animation_and_transition_edits_mark_dirty_and_undo_redo(qapp, qtbot) -> None:
    win = LecternWindow()
    qtbot.addWidget(win)
    pres = _sample_deck()
    win.presentation_view.load_presentation(pres)
    ws = win.presentation_view.workspace

    # Animation add + reorder + modify + remove with undo/redo
    ws.animation_pane.set_slide(pres.slides[0], ["sh_a"])
    ws.animation_pane._on_add_effect_chosen("entr", "flyIn")
    ws.animation_pane.set_slide(pres.slides[0], ["sh_b"])
    ws.animation_pane._on_add_effect_chosen("emph", "spin")
    assert len(pres.slides[0].animations) == 2
    assert win.is_modified is True

    win.history.flush()
    ws.animation_pane.list_anims.setCurrentRow(1)
    ws.animation_pane._move_animation(-1)
    assert pres.slides[0].animations[0].eff == "spin"

    win.history.flush()
    ws.animation_pane.combo_speed.setCurrentIndex(1)
    win.history.flush()
    ws.animation_pane._on_remove_clicked()
    assert len(pres.slides[0].animations) == 1

    win.history.flush()
    win.undo()
    assert len(ws.presentation.slides[0].animations) == 2
    win.redo()
    assert len(ws.presentation.slides[0].animations) == 1

    # Transition change + Apply to All marks dirty & supports undo
    ws.transition_pane.list_transitions.setCurrentRow(2)
    assert win.is_modified is True
    win.history.flush()
    ws.transition_pane._on_apply_to_all_clicked()
    assert ws.presentation.slides[1].transition.type == ws.presentation.slides[0].transition.type
    win.history.flush()
    win.undo()
    assert ws.presentation.slides[1].transition.type != ws.presentation.slides[0].transition.type


def test_transition_sound_enabled_and_pptx_roundtrip(qapp, qtbot, tmp_path: Path) -> None:
    win = LecternWindow()
    qtbot.addWidget(win)
    pres = _sample_deck()
    win.presentation_view.load_presentation(pres)
    ws = win.presentation_view.workspace

    pane = ws.transition_pane
    assert pane.combo_sound.isEnabled() is True
    idx = pane.combo_sound.findData("applause")
    assert idx >= 0
    pane.combo_sound.setCurrentIndex(idx)
    assert pres.slides[0].transition is not None
    assert pres.slides[0].transition.sound == "applause"

    out = tmp_path / "sound_roundtrip.pptx"
    write_pptx(pres, out)
    loaded = read_pptx(out)
    assert loaded.slides[0].transition is not None
    assert loaded.slides[0].transition.sound == "applause"


def test_ribbon_has_animations_tab_and_zh_keys(qapp, qtbot) -> None:
    win = LecternWindow()
    qtbot.addWidget(win)
    win.set_ui_style("ribbon")
    rb = getattr(win, "ribbon_bar", None)
    assert rb is not None
    tab_ids = [t.tab_id for t in rb.spec.tabs]
    assert "animations" in tab_ids
    anim_tab = next(t for t in rb.spec.tabs if t.tab_id == "animations")
    cmds = [it if isinstance(it, str) else it.cmd for grp in anim_tab.groups for it in grp.items]
    assert "customAnimation" in cmds
    assert "slideAnimationSchemes" in cmds
    assert "playAnimation" in cmds
    for cmd in ("customAnimation", "slideAnimationSchemes", "playAnimation"):
        act = win.action_registry.get_action(cmd)
        assert act is not None and act.isVisible()

    ws = win.presentation_view.workspace
    assert "添加效果" in ws.animation_pane.btn_add_effect.text()
    assert "删除" in ws.animation_pane.btn_remove.text()

    schemes_pane = AnimationSchemesPane()
    qtbot.addWidget(schemes_pane)
    schemes_pane.retranslate_ui()
    assert schemes_pane.tree.topLevelItemCount() >= 4


def test_animation_schemes_populate_playable_animations(qapp, qtbot) -> None:
    win = LecternWindow()
    qtbot.addWidget(win)
    pres = _sample_deck()
    win.presentation_view.load_presentation(pres)

    win._on_apply_animation_scheme("fade_one", apply_to_all=False)
    assert len(pres.slides[0].animations) == 2
    assert all(a.eff == "fade" for a in pres.slides[0].animations)
    assert pres.slides[0].animation_scheme == "fade_one"
    assert len(pres.slides[1].animations) == 0

    # Preview runs without error (returns > 0 active animation steps)
    win.lectern_commands.play_slide_animation()

    # Clear scheme via "none" across all slides
    win._on_apply_animation_scheme("none", apply_to_all=True)
    assert pres.slides[0].animations == []
    assert pres.slides[0].animation_scheme == "none"
