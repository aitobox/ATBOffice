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
