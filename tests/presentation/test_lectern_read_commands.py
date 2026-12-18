# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``lectern.read.*``: what an agent sees of a deck, without a window (#710)."""

from __future__ import annotations

import base64

from atboffice.control.commands import ERROR_FAILED, ERROR_INVALID_PARAMS
from atboffice.modules.presentation.commands import read
from tests.presentation.lectern_command_helpers import Lectern


def _deck() -> Lectern:
    deck = Lectern(slides=2)
    title = next(s for s in deck.pres.slides[0].shapes if s.placeholder is not None)
    deck.ok("lectern.text.set", slide=0, shape_id=title.id, text="Quarterly review")
    deck.ok("lectern.shape.insert", slide=1, geom="ellipse", text="Hello\nWorld")
    deck.ok("lectern.table.insert", slide=1, data=[["A", "B"], ["1", "2"]])
    deck.ok(
        "lectern.chart.insert", slide=1, categories=["Q1"], series=[{"name": "S", "values": [3]}]
    )
    deck.ok("lectern.smartart.insert", slide=1, nodes=["One", {"text": "Two", "kids": ["Kid"]}])
    deck.ok("lectern.notes.set", slide=1, text="Say hello")
    deck.ok("lectern.comment.add", slide=1, text="Looks good", author="Ana")
    deck.ok("lectern.transition.set", slides=[1], type="fade")
    return deck


def test_list_slides_gives_titles_and_counts_and_records_nothing(qapp) -> None:
    deck = _deck()
    steps, revision = deck.steps, deck.session.revision
    data = deck.ok("lectern.read.list_slides")
    assert data["count"] == 2 and data["width"] == deck.pres.w
    first, second = data["slides"]
    assert first["title"] == "Quarterly review"
    assert (second["shapes"], second["has_notes"], second["comments"]) == (
        6,
        True,
        1,
    )  # two layout placeholders and four inserted
    assert second["transition"] == "fade"
    assert (deck.steps, deck.session.revision) == (steps, revision)


def test_get_slide_returns_ids_the_editing_commands_take(qapp) -> None:
    deck = _deck()
    data = deck.ok("lectern.read.get_slide", slide=1)
    shapes = {s["id"]: s for s in data["shapes"]}
    assert shapes["sh_1"]["text"] == "Hello\nWorld"
    assert [p["text"] for p in shapes["sh_1"]["paragraphs"]] == ["Hello", "World"]
    table = next(s for s in data["shapes"] if "table" in s)
    assert table["table"] == [["A", "B"], ["1", "2"]]
    chart = next(s for s in data["shapes"] if "chart" in s)
    assert chart["chart"]["series"] == [{"name": "S", "values": [3.0]}]
    diagram = next(s for s in data["shapes"] if "smartart" in s)
    assert diagram["smartart"]["nodes"] == [
        {"text": "One"},
        {"text": "Two", "kids": [{"text": "Kid"}]},
    ]
    assert data["notes"] == "Say hello"
    assert data["comments"][0]["author"] == "Ana"
    assert data["transition"]["type"] == "fade"

    # The id read back moves the shape.
    deck.ok("lectern.shape.move", slide=1, shape_id="sh_1", x=1, y=2)
    shapes = deck.ok("lectern.read.get_slide", slide=1)["shapes"]
    moved = next(s for s in shapes if s["id"] == "sh_1")
    assert (moved["x"], moved["y"]) == (1, 2)
    assert deck.error("lectern.read.get_slide", slide=9) == ERROR_INVALID_PARAMS


def test_render_slide_png_draws_without_changing_the_deck(qapp) -> None:
    deck = _deck()
    before = deck.pres.to_dict() if hasattr(deck.pres, "to_dict") else None
    data = deck.ok("lectern.read.render_slide_png", slide=1, width=320)
    png = base64.b64decode(data["png_base64"])
    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    assert data["width"] == 320 and data["height"] == round(320 * deck.pres.h / deck.pres.w)
    if before is not None:
        assert deck.pres.to_dict() == before
    assert deck.steps == 8


def test_render_reports_a_missing_renderer_as_a_failure(qapp, monkeypatch) -> None:
    deck = _deck()

    def no_app(*_args):  # type: ignore[no-untyped-def]
        raise RuntimeError("drawing a slide needs a running QApplication")

    monkeypatch.setattr(read, "_renderer", lambda: no_app)
    assert deck.error("lectern.read.render_slide_png", slide=0) == ERROR_FAILED
    assert deck.ok("lectern.read.list_slides")["count"] == 2
