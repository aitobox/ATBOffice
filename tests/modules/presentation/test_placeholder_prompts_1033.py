# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1033: placeholder prompts in the layout's own style, and prompts an object only touches."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtGui import QColor, QTextCursor

from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.io.pptx_writer import write_pptx
from atboffice.modules.presentation.models.designs import build_design
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.shape import Fill, Shape
from atboffice.modules.presentation.models.slide import Slide, create_slide
from atboffice.modules.presentation.models.text import TextBody
from atboffice.modules.presentation.views.shape_item import ShapeGraphicsItem
from atboffice.modules.presentation.views.slide_canvas import SlideScene

DECK = Path(__file__).parents[2] / "docs/powerpoint/pptx/libreoffice__master-slides.pptx"


def _items(slide: Slide, pres: Presentation) -> tuple[SlideScene, list[ShapeGraphicsItem]]:
    scene = SlideScene(slide=slide, presentation=pres)
    found = [i for i in scene.items() if isinstance(i, ShapeGraphicsItem) and i.model.placeholder]
    return scene, sorted(found, key=lambda i: i.model.y)


def _blank() -> Presentation:
    design = build_design("default", 960.0, 540.0)
    return Presentation(designs={design.id: design})


def _new_dark_slide() -> tuple[Presentation, Slide]:
    pres = read_pptx(DECK)
    first = pres.slides[0]
    slide = create_slide(first.layout, pres.get_design_for_slide(first))
    pres.insert_slide(1, slide)
    return pres, slide


def test_new_slide_has_the_prompts_of_its_layout(qapp) -> None:
    pres, slide = _new_dark_slide()
    date, title, subtitle = (s.text for s in slide.shapes)
    assert [t.prompt_run.color for t in (date, title, subtitle)] == ["#30BA77", "bg1", "accent1"]
    assert date.prompt_run.text == "00 MONTH 2022"
    # The master's dash is not shown: the layout turns bullets off.
    assert title.paragraphs[0].props["bu"] == {"t": "none"}
    assert date.paragraphs[0].props["algn"] == "r"
    # Nothing is typed yet, and two slides do not share a style.
    assert all(t.is_empty() for t in (date, title, subtitle))
    other = create_slide(slide.layout, pres.get_design_for_slide(slide))
    assert other.shapes[1].text.prompt_run is not title.prompt_run


def test_new_slide_reads_back_with_the_same_prompts(qapp) -> None:
    pres, slide = _new_dark_slide()
    again = read_pptx(write_pptx(pres)).slides[1]
    assert [s.text.prompt_run for s in again.shapes] == [s.text.prompt_run for s in slide.shapes]
    assert all(s.text.is_empty() for s in again.shapes)


def test_applying_a_layout_keeps_typed_text_and_styles_empty_placeholders(qapp) -> None:
    pres, slide = _new_dark_slide()
    slide.shapes[1].text = TextBody.from_text("Typed")
    pres.apply_layout(slide, slide.layout)
    assert any(s.text.plain_text == "Typed" for s in slide.shapes)
    assert all(s.text.prompt_run is not None for s in slide.shapes)


def test_typing_starts_in_the_style_of_the_prompt(qapp) -> None:
    pres, slide = _new_dark_slide()
    _scene, items = _items(slide, pres)
    editor = items[1].start_text_editing()
    editor.textCursor().insertText("Hello")
    run = editor.to_text_body().paragraphs[0].runs[0]
    assert (run.text, run.color, run.size) == ("Hello", "bg1", 60.0)
    assert run.font == "Poppins Medium"


@pytest.mark.parametrize("ink", ["#FFFFFF", "#101010"])
def test_prompt_takes_the_masters_colour_without_a_custom_layout(qapp, monkeypatch, ink) -> None:
    pres = _blank()
    design = next(iter(pres.designs.values()))
    design.text_styles = {"title": {0: {"color": ink}}, "body": {0: {"color": ink}}}
    slide = create_slide("text", design)
    pres.insert_slide(0, slide)
    _scene, items = _items(slide, pres)
    seen: list[str | None] = []
    monkeypatch.setattr(
        ShapeGraphicsItem,
        "_paint_text",
        lambda _s, _p, _w, _h, text_body, use_autofit_cache: seen.append(
            text_body.paragraphs[0].runs[0].color
        ),
    )
    for item in items:
        item._paint_placeholder_prompt(None, 100.0, 100.0)
    assert seen == [ink, ink]
    # Text typed on a dark slide can be read; on a light one it starts black as before.
    light = QColor(ink).lightness() > 128
    assert items[0].light_placeholder_color() == (ink if light else None)
    editor = items[0].start_text_editing()
    cursor: QTextCursor = editor.textCursor()
    cursor.insertText("x")
    typed = editor.to_text_body().paragraphs[0].runs[0].color
    assert typed == (ink if light else "#000000")


def _title_beside(x: float, w: float) -> bool:
    """Whether a title prompt shows with an object from ``x`` over part of it."""
    pres = _blank()
    slide = create_slide("title", next(iter(pres.designs.values())))
    title = slide.shapes[0]
    slide.shapes.append(
        Shape(id="video", type="rect", x=title.x + x, y=title.y, w=w, h=title.h, fill=Fill())
    )
    pres.insert_slide(0, slide)
    _scene, items = _items(slide, pres)
    item = next(i for i in items if i.model is title or i.model.id == title.id)
    return item._shows_placeholder_prompts()


def test_an_object_that_only_touches_the_prompt_leaves_it(qapp) -> None:
    """A video over the left fifth of the title (tdf106867): PowerPoint shows the title."""
    assert _title_beside(0.0, 160.0)
    assert not _title_beside(200.0, 400.0)
