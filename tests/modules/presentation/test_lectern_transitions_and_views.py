# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Tests for Issue #668: Lectern transition/animation timing, orientation, and Reading View."""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication, QComboBox, QDoubleSpinBox

from atboffice.core.settings import AppSettings
from atboffice.modules.presentation.models.slide import Animation
from atboffice.ui.shell.lectern_window import LecternWindow


@pytest.fixture(autouse=True)
def _reset_theme_settings():
    AppSettings.reset_instance()
    yield
    AppSettings.reset_instance()


def test_lectern_transitions_animations_orientation_and_views(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    win = LecternWindow()
    try:
        win.set_theme("blue", style="ribbon")
        rb = win.ribbon_bar
        assert rb is not None

        for cmd in (
            "transitionPreview",
            "transitionApplyAll",
            "transitionOnClick",
            "transitionAutoAfter",
            "animEffectOptions",
            "slideOrientation",
            "viewReading",
            "zoomFit",
        ):
            assert win.action_registry.has_command(cmd), f"Missing handler for {cmd}"
            assert not rb.resolve_icon(cmd).isNull(), f"Missing Ribbon icon for {cmd}"

        ws = win.presentation_view.workspace
        pres = win.presentation_view.presentation
        # Ensure at least 2 slides
        if len(pres.slides) < 2:
            win.add_new_slide()
        s0 = pres.slides[0]
        s1 = pres.slides[1]
        ws.set_current_slide(0)

        # Transition controls: preview, click, after, dur widget, apply all
        previewed: list[bool] = []
        monkeypatch.setattr(ws, "preview_transition", lambda: previewed.append(True))
        win.action_registry.trigger_action("transitionPreview")
        assert previewed == [True]

        rb.select_tab("transitions")
        s0.transition.type = "fade"
        dur_spin = rb.findChild(QDoubleSpinBox, "Lectern_TransitionDurSpin")
        assert dur_spin is not None
        dur_spin.setValue(2.5)
        qapp.processEvents()
        assert s0.transition.dur == pytest.approx(2.5)

        win.action_registry.trigger_action("transitionOnClick")
        assert s0.transition.click is False
        win.action_registry.trigger_action("transitionAutoAfter")
        assert s0.transition.after is not None

        win.action_registry.trigger_action("transitionApplyAll")
        assert s1.transition.type == "fade"
        assert s1.transition.dur == pytest.approx(2.5)

        # Animation controls: effect options + start/dur/delay widgets
        shape_id = s0.shapes[0].id if s0.shapes else 1
        s0.animations.append(Animation(id=1, sid=shape_id, cls="entr", eff="fly"))
        ws.transition_pane.set_slide(s0)
        ws.animation_pane.set_slide(s0, [shape_id])

        win.action_registry.trigger_action("animEffectOptions")
        assert s0.animations[0].dir is not None

        rb.select_tab("animations")
        start_combo = rb.findChild(QComboBox, "Lectern_AnimStartCombo")
        anim_dur = rb.findChild(QDoubleSpinBox, "Lectern_AnimDurSpin")
        anim_delay = rb.findChild(QDoubleSpinBox, "Lectern_AnimDelaySpin")
        assert start_combo is not None and anim_dur is not None and anim_delay is not None

        idx = start_combo.findData("withPrev")
        assert idx >= 0
        start_combo.setCurrentIndex(idx)
        anim_dur.setValue(1.5)
        anim_delay.setValue(0.75)
        qapp.processEvents()
        assert s0.animations[0].start == "withPrev"
        assert s0.animations[0].dur == pytest.approx(1.5)
        assert s0.animations[0].delay == pytest.approx(0.75)

        # Slide orientation swaps pres.w & pres.h
        w_before, h_before = pres.w, pres.h
        win.action_registry.trigger_action("slideOrientation")
        assert pres.w == h_before and pres.h == w_before
        win.action_registry.trigger_action("slideOrientation")
        assert pres.w == w_before and pres.h == h_before

        # Reading View & Zoom Fit
        win.action_registry.trigger_action("viewReading")
        assert win.presentation_view.view_mode == "reading"
        assert win.action_registry.get_action("viewReading").isChecked() is True

        win.action_registry.trigger_action("viewNormal")
        assert win.presentation_view.view_mode == "normal"

        win.resize(1200, 800)
        win.show()
        qapp.processEvents()
        ws.set_zoom(0.5)
        assert ws.canvas_view.zoom == pytest.approx(0.5)
        win.action_registry.trigger_action("zoomFit")
        assert getattr(ws, "is_auto_fit", False) is True or ws.canvas_view.zoom > 0.5

        win.retranslate_ui()
    finally:
        win.close()
