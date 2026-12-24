# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The styles and the stacking order the three editors share."""

from __future__ import annotations

import pytest

from atboffice.drawing.object_styles import (
    ARROWS,
    EFFECTS,
    NO_SHADOW,
    arrow_ends,
    arrows_of,
    effect_of,
    effect_parts,
)
from atboffice.drawing.stacking import restack


@pytest.mark.parametrize("key", ARROWS)
def test_arrowheads_are_recognised_whatever_their_size(key):
    head, tail = arrow_ends(key)
    for end in (head, tail):
        if end:
            end["w"] = "lg"
    assert arrows_of(head, tail) == key


def test_arrowheads_of_a_file_need_not_be_on_the_list():
    assert arrows_of({"type": "diamond"}, None) is None
    assert arrows_of({"type": "none"}, "") == "none"


@pytest.mark.parametrize("key", EFFECTS)
def test_an_effect_is_recognised(key):
    assert effect_of(*effect_parts(key, {"rad": 1.0})) == key


def test_no_shadow_leaves_the_glow():
    assert effect_parts(NO_SHADOW, {"rad": 1.0}) == (None, {"rad": 1.0})


@pytest.mark.parametrize(
    ("chosen", "where", "after"),
    [
        ("a", "forward", "bacd"),
        ("ab", "forward", "cabd"),
        ("ac", "forward", "badc"),
        ("cd", "forward", "abcd"),
        ("bd", "forward", "acbd"),
        ("ab", "backward", "abcd"),
        ("bd", "backward", "badc"),
        ("ca", "front", "bdac"),
        ("db", "back", "bdac"),
    ],
)
def test_objects_move_without_passing_each_other(chosen, where, after):
    class Thing:
        def __init__(self, name: str) -> None:
            self.name = name

    things = [Thing(n) for n in "abcd"]
    moved = restack(things, {id(t) for t in things if t.name in chosen}, where)
    assert "".join(t.name for t in moved) == after


def test_a_step_passes_the_next_object_on_the_same_page():
    pages = [("a", 1), ("b", 2), ("c", 1)]
    moved = restack(pages, {id(pages[0])}, "forward", lambda a, b: a[1] == b[1])
    assert moved == [("b", 2), ("c", 1), ("a", 1)]


def test_an_unknown_move_is_refused():
    with pytest.raises(ValueError, match="sideways"):
        restack([], set(), "sideways")
