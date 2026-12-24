# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Ledger's object commands with the settings Quire and Lectern have."""

from __future__ import annotations

import pytest

from atboffice.modules.spreadsheet.models.floating_object import CellAnchorPoint, FloatingObject
from tests.spreadsheet.ledger_command_helpers import Book


def _object(object_id: int, kind: str = "rect", **kw) -> FloatingObject:
    return FloatingObject(
        id=object_id,
        name=kind,
        kind=kind,
        from_point=CellAnchorPoint(col=1, row=1),
        to_point=CellAnchorPoint(col=4, row=9),
        **kw,
    )


def _book(*objects: FloatingObject) -> Book:
    book = Book()
    book.sheet().drawings = list(objects)
    return book


def test_objects_are_styled_together_in_one_step():
    book = _book(_object(1), _object(2))
    look = {"fill": "#112233", "line": "#445566", "line_width": 2.25, "line_dash": "sysDot"}
    book.ok("ledger.object.style", object_ids=[1, 2], effect="shadow_bottom", **look)
    for obj in book.sheet().drawings:
        assert (obj.fill_color, obj.line_color, obj.line_width) == ("#112233", "#445566", 2.25)
        assert obj.line_dash == "sysDot"
    assert book.steps == 1
    book.undo()
    assert all(o.fill_color != "#112233" for o in book.sheet().drawings)


def test_turning_and_flipping():
    book = _book(_object(1))
    book.ok("ledger.object.turn", object_ids=[1], by=90)
    book.ok("ledger.object.turn", object_ids=[1], by=-180)
    book.ok("ledger.object.turn", object_ids=[1], flip="horizontal")
    obj = book.sheet().drawings[0]
    assert obj.rotation % 360 in (90, 270) and obj.flip_h
    book.undo()
    assert not book.sheet().drawings[0].flip_h


@pytest.mark.parametrize(
    "params",
    [
        {"object_ids": []},
        {"object_ids": [1], "fill": "red"},
        {"object_ids": [1], "line_width": -1},
        {"object_ids": [9], "fill": "#112233"},
        {"object_ids": [2], "fill": "#112233"},
    ],
)
def test_wrong_settings_change_nothing(params):
    book = _book(_object(1), _object(2, "chart"))
    assert book.error("ledger.object.style", **params)
    assert book.steps == 0


def test_only_the_lines_among_the_objects_get_arrowheads():
    book = _book(_object(1), _object(2, "line"))
    assert book.error("ledger.object.style", object_ids=[1], arrows="end")
    book.ok("ledger.object.style", object_ids=[1, 2], arrows="both")
    box, line = book.sheet().drawings
    assert (box.head_end, box.tail_end) == ("", "")
    assert (line.head_end, line.tail_end, line.geometry) == ("triangle", "triangle", "line")
    book.ok("ledger.object.style", object_ids=[2], arrows="none")
    assert line.head_end_spec is None and line.tail_end == ""
    book.undo()
    book.undo()
    assert book.sheet().drawings[1].tail_end == ""


def test_taking_the_shadow_away_keeps_the_glow():
    glow = {"rad": 5.0, "color": "#FF0000", "alpha": 0.5}
    book = _book(_object(1, shadow={"blur": 3.0}, glow=dict(glow)))
    book.ok("ledger.object.style", object_ids=[1], effect="no_shadow")
    obj = book.sheet().drawings[0]
    assert obj.shadow is None and obj.glow == glow


def test_objects_are_hidden_and_renamed_with_undo():
    book = _book(_object(1), _object(2, "chart"), _object(3, "slicer"))
    book.ok("ledger.object.set_visible", object_ids=[1, 2], visible=False)
    assert [o.hidden for o in book.sheet().drawings] == [True, True, False] and book.steps == 1
    book.ok("ledger.object.rename", object_id=2, name=" Sales ")
    assert book.sheet().drawings[1].name == "Sales"
    book.undo()
    book.undo()
    assert [(o.name, o.hidden) for o in book.sheet().drawings[:2]] == [
        ("rect", False),
        ("chart", False),
    ]
    assert book.error("ledger.object.rename", object_id=1, name="  ")
    assert book.error("ledger.object.rename", object_id=3, name="x")  # its filter knows the name
    assert book.error("ledger.object.set_visible", object_ids=[9])


def test_objects_are_stacked_together_and_stop_at_the_end():
    book = _book(*(_object(n, z_index=n) for n in (1, 2, 3, 4)))

    def order() -> list[int]:
        return [o.id for o in sorted(book.sheet().drawings, key=lambda o: o.z_index)]

    book.ok("ledger.object.reorder", object_ids=[1, 2], where="forward")
    assert order() == [3, 1, 2, 4]
    book.ok("ledger.object.reorder", object_ids=[3, 1], where="front")
    assert order() == [2, 4, 3, 1]
    book.ok("ledger.object.reorder", object_ids=[3, 1], where="forward")
    assert order() == [2, 4, 3, 1]
    book.undo()
    book.undo()
    assert order() == [3, 1, 2, 4]


def test_a_protected_sheet_keeps_its_objects():
    book = _book(_object(1))
    book.ok("ledger.protect.sheet")
    assert book.error("ledger.object.set_visible", object_ids=[1], visible=False)
    assert book.error("ledger.object.reorder", object_ids=[1], where="front")
    assert not book.sheet().drawings[0].hidden
