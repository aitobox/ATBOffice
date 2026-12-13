# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#624: slide show navigation and animation schemes behave like PowerPoint 2003.

Home/End skip hidden slides; a Previous press during a transition only completes it,
as Next does; animation schemes animate the title and body text, never footers or
decorations; Appear and Dim dims the previous bullet; schemes set their transition.
"""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from atboffice.modules.presentation.animation_schemes import (
    apply_animation_scheme,
    scheme_targets,
)
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.shape import PlaceholderInfo, Shape
from atboffice.modules.presentation.models.slide import Slide, Transition
from atboffice.modules.presentation.models.text import TextBody
from atboffice.modules.presentation.slideshow.animations import (
    apply_step_state,
    compile_steps,
)
from atboffice.modules.presentation.slideshow.slideshow_view import SlideShowView
from atboffice.ui.shell.lectern_window import LecternWindow


def _deck(n: int = 4) -> Presentation:
    pres = Presentation.create_new()
    while len(pres.slides) < n:
        pres.add_slide("text")
    return pres


@pytest.fixture
def show_factory(qapp):
    views: list[SlideShowView] = []

    def make(pres: Presentation, start: int = 0) -> SlideShowView:
        view = SlideShowView(pres, start_slide_index=start)
        view.show()
        view.finish_transition_now()
        views.append(view)
        return view

    yield make
    for view in views:
        view.end_show(prompt_ink=False)
        view.close()


def test_home_skips_hidden_slides(show_factory):
    pres = _deck()
    pres.slides[0].hidden = True
    view = show_factory(pres, start=2)
    QTest.keyClick(view, Qt.Key.Key_Home)
    view.finish_transition_now()
    assert view.current_slide_index == 1


def test_end_skips_hidden_slides(show_factory):
    pres = _deck()
    pres.slides[3].hidden = True
    view = show_factory(pres, start=0)
    QTest.keyClick(view, Qt.Key.Key_End)
    view.finish_transition_now()
    assert view.current_slide_index == 2


def test_home_and_end_go_to_the_ends_when_every_slide_is_hidden(show_factory):
    pres = _deck(3)
    for s in pres.slides:
        s.hidden = True
    view = show_factory(pres, start=1)
    view.last_slide()
    assert view.current_slide_index == 2
    view.first_slide()
    assert view.current_slide_index == 0


def test_previous_during_a_transition_only_completes_it(show_factory):
    pres = _deck()
    for s in pres.slides:
        s.transition = Transition(type="fade", speed="slow")
    view = show_factory(pres, start=3)
    view.prev_slide()
    assert view.in_transition and view.current_slide_index == 2
    view.prev_slide()
    assert not view.in_transition
    assert view.current_slide_index == 2
    view.prev_slide()
    view.finish_transition_now()
    assert view.current_slide_index == 1


def _scheme_slide() -> Slide:
    def ph(sid: str, kind: str, text: str) -> Shape:
        return Shape(
            id=sid,
            type="text",
            placeholder=PlaceholderInfo(type=kind),
            text=TextBody.from_plain_text(text),
        )

    return Slide(
        id="sl",
        layout="text",
        shapes=[
            Shape(id="deco_line", type="line", geom="line"),
            Shape(id="deco_box", type="shape", geom="rect"),
            ph("title", "title", "Agenda"),
            ph("body", "body", "One\nTwo\nThree"),
            ph("date", "dt", "1/1/2027"),
            ph("foot", "ftr", "Confidential"),
            ph("num", "sldNum", "3"),
        ],
    )


def test_schemes_animate_title_and_body_but_not_footers_or_decorations():
    slide = _scheme_slide()
    assert [sh.id for sh in scheme_targets(slide)] == ["title", "body"]
    apply_animation_scheme(slide, "fade_all")
    assert {a.sid for a in slide.animations} == {"title", "body"}
    assert slide.animation_scheme == "fade_all"


def test_appear_and_dim_dims_the_previous_bullet():
    slide = _scheme_slide()
    apply_animation_scheme(slide, "appear_dim")
    steps = compile_steps(slide)
    # Title on entry, then one click per bullet.
    assert len(steps) == 4
    states = apply_step_state(steps, 3)
    assert states["body_0"].visible and states["body_0"].opacity < 1.0
    assert states["body_1"].visible and states["body_1"].opacity == 1.0
    assert not states["body_2"].visible
    states = apply_step_state(steps, 4)
    assert states["body_1"].opacity < 1.0 and states["body_2"].opacity == 1.0


def test_appear_and_appear_and_dim_differ():
    plain, dimmed = _scheme_slide(), _scheme_slide()
    apply_animation_scheme(plain, "appear")
    apply_animation_scheme(dimmed, "appear_dim")
    effects = {(a.cls, a.eff) for a in dimmed.animations}
    assert ("emph", "transparency") in effects
    assert ("emph", "transparency") not in {(a.cls, a.eff) for a in plain.animations}


def test_schemes_apply_their_transition():
    slide = _scheme_slide()
    apply_animation_scheme(slide, "faded_wipe")
    assert slide.transition is not None and slide.transition.type == "fade"
    apply_animation_scheme(slide, "checkerboard")
    assert slide.transition.type == "checker"


def test_a_scheme_without_a_transition_keeps_the_slide_transition():
    slide = _scheme_slide()
    slide.transition = Transition(type="push", dir="l")
    apply_animation_scheme(slide, "appear")
    assert slide.transition.type == "push"


def test_window_applies_scheme_to_selected_slides_and_records_undo(qapp):
    win = LecternWindow()
    try:
        pres = win.presentation_view.presentation
        pres.slides[:] = [_scheme_slide(), _scheme_slide()]
        pres.slides[1].id = "sl2"
        win.presentation_view.workspace.load_presentation(pres)
        win.history.reset()
        win.set_modified(False)
        win._on_apply_animation_scheme("faded_wipe", apply_to_all=False)
        QApplication.processEvents()
        win.history.flush()
        assert pres.slides[0].transition.type == "fade"
        assert pres.slides[1].animations == []
        assert {a.sid for a in pres.slides[0].animations} == {"title", "body"}
        win.undo()
        assert win.presentation_view.presentation.slides[0].animations == []
    finally:
        win.set_modified(False)
        win.close()


def test_a_paragraph_that_has_not_appeared_is_not_drawn(qapp):
    from atboffice.modules.presentation.slideshow.animations import FrameState
    from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity

    pres = Presentation.create_new()
    body = TextBody.from_plain_text("FIRST LINE\nSECOND LINE")
    for para in body.paragraphs:
        for run in para.runs:
            run.size = 40
            run.color = "#000000"
    slide = Slide(id="r", shapes=[Shape(id="tb", type="text", x=40, y=40, w=800, h=400, text=body)])

    def ink(states):
        img = render_slide_high_fidelity(slide, pres, 480, 270, frame_states=states)
        return sum(
            1
            for x in range(0, 480, 2)
            for y in range(0, 270, 2)
            if img.pixelColor(x, y).lightness() < 100
        )

    full = ink({"tb_0": FrameState(), "tb_1": FrameState()})
    one_hidden = ink({"tb_0": FrameState(), "tb_1": FrameState(visible=False, opacity=0.0)})
    dimmed = ink({"tb_0": FrameState(opacity=0.5), "tb_1": FrameState()})
    assert 0 < one_hidden < full
    assert dimmed < full
    # The model itself is untouched.
    assert body.paragraphs[1].runs[0].color == "#000000"
