# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Issue #727 Control commands: text box layout, show options, text to SmartArt."""

from __future__ import annotations

from atboffice.control.commands import ERROR_INVALID_PARAMS
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.models.slide import Slide
from atboffice.modules.presentation.models.text import Paragraph, TextBody, TextRun
from tests.presentation.lectern_command_helpers import Lectern


def _deck_with_text(*lines: tuple[str, int]) -> Lectern:
    shape = Shape(id="tb1", type="text", x=50, y=60, w=300, h=200)
    shape.text = TextBody(
        paragraphs=[Paragraph(runs=[TextRun(text=t)], level=lvl) for t, lvl in lines]
    )
    pres = Presentation()
    pres.slides = [Slide(id="s1", shapes=[shape])]
    return Lectern(pres)


def _shape(deck: Lectern, sid: str) -> Shape:
    return next(sh for sh in deck.pres.slides[0].shapes if sh.id == sid)


def test_set_body_anchor_and_columns_is_one_undo_step(qapp) -> None:
    deck = _deck_with_text(("One", 0))
    before = deck.steps
    data = deck.ok("lectern.text.set_body", slide=0, shape_id="tb1", anchor="ctr", columns=2)
    body = _shape(deck, "tb1").text
    assert (data["anchor"], data["columns"]) == ("ctr", 2)
    assert (body.anchor, body.cols, body.has_explicit_cols) == ("ctr", 2, True)
    assert deck.steps == before + 1
    deck.undo()
    body = _shape(deck, "tb1").text
    assert (body.anchor, body.cols) == ("t", 1)


def test_set_body_rejects_bad_values(qapp) -> None:
    deck = _deck_with_text(("One", 0))
    assert deck.error("lectern.text.set_body", slide=0, shape_id="tb1", anchor="mid") == (
        ERROR_INVALID_PARAMS
    )
    assert deck.error("lectern.text.set_body", slide=0, shape_id="tb1", columns=0) == (
        ERROR_INVALID_PARAMS
    )


def test_show_options_toggle_and_undo(qapp) -> None:
    deck = Lectern()
    assert deck.pres.show.use_timings is True and deck.pres.show.presenter_view is False
    data = deck.ok("lectern.show.set_options", use_timings=False, presenter_view=True)
    assert data["use_timings"] is False and data["presenter_view"] is True
    assert deck.pres.show.presenter_view is True
    deck.undo()
    assert deck.pres.show.use_timings is True and deck.pres.show.presenter_view is False


def test_convert_text_to_smartart_nests_by_outline_level(qapp) -> None:
    deck = _deck_with_text(("Plan", 0), ("Design", 1), ("Build", 1), ("Ship", 0), ("", 0))
    data = deck.ok("lectern.smartart.convert_text", slide=0, shape_id="tb1", layout="process")
    shapes = deck.pres.slides[0].shapes
    assert not any(sh.id == "tb1" for sh in shapes)
    diagram = _shape(deck, data["id"]) if "id" in data else shapes[-1]
    assert diagram.sa["layout"] == "process"
    items = diagram.sa["items"]
    assert [it["text"] for it in items] == ["Plan", "Ship"]
    assert [k["text"] for k in items[0]["kids"]] == ["Design", "Build"]
    assert data["nodes"] == 2
    assert (diagram.x, diagram.y) == (50, 60)
    deck.undo()
    assert _shape(deck, "tb1").text.plain_text.startswith("Plan")


def test_convert_empty_text_is_refused(qapp) -> None:
    deck = _deck_with_text(("", 0))
    assert deck.error("lectern.smartart.convert_text", slide=0, shape_id="tb1") == (
        ERROR_INVALID_PARAMS
    )
