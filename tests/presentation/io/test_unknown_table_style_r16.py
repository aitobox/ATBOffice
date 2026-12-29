# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1212: a table whose style the file does not describe is not painted in the default style."""

from __future__ import annotations

import pytest
from PySide6.QtGui import QImage

from atboffice.modules.presentation.io.pptx_table_styles import (
    DEFAULT_STYLE,
    MEDIUM_STYLE_1,
    NO_STYLE_NO_GRID,
    TABLE_GRID,
    TableStyleCatalog,
    apply_table_style,
    resolve_style_parts,
    restyle,
)
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from tests.presentation.pptx_r9_helpers import edited, load

DECK = "tdf135843_insideH"
UNKNOWN = "{01234567-89AB-CDEF-0123-456789ABCDEF}"


def _parts(style_id: str, default_id: str = DEFAULT_STYLE):
    return resolve_style_parts(
        style_id,
        TableStyleCatalog(default_id=default_id),
        lambda _e: (None, 1.0),
        lambda _e: {},
        lambda slot: slot,
        lambda color, value: f"{color}|{value}",
    )


def _colors(image: QImage) -> set[str]:
    return {
        image.pixelColor(x, y).name()
        for x in range(0, image.width(), 2)
        for y in range(0, image.height(), 2)
    }


def test_the_deck_shows_lines_and_no_fill(qapp) -> None:
    pres = load(DECK)
    image = render_slide_high_fidelity(pres.slides[0], pres, 1280, round(1280 * pres.h / pres.w))
    table = next(s for s in pres.slides[0].shapes if s.type == "table")
    scale = 1280 / pres.w
    colors = _colors(image)
    assert "#f0ffea" not in colors and "#a0ff5f" not in colors

    def dark(x: float, y: float) -> bool:
        """A dark blue pixel within two pixels of a slide position."""
        px, py = round(x * scale), round(y * scale)
        return any(
            image.pixelColor(px + dx, py + dy).lightness() < 140
            for dx in range(-2, 3)
            for dy in range(-2, 3)
        )

    heights = [row["h"] for row in table.tbl["rows"]]
    y = table.y
    for height in heights:  # the outer lines run past every row, merged cells too
        middle = y + height / 2
        assert dark(table.x, middle) and dark(table.x + table.w, middle)
        y += height
    first_row = table.y + heights[0] / 2
    column = table.x + table.tbl["cols"][0]
    assert not dark(column, first_row)  # no line between columns
    assert dark(table.x + table.w / 4, table.y + heights[0])


def test_the_table_survives_a_save() -> None:
    before, after, _data = edited(DECK)
    path = ".//{*}tableStyleId"
    assert before.findtext(path) == after.findtext(path)
    cells = ".//{*}tcPr"
    assert [len(c) for c in before.findall(cells)] == [len(c) for c in after.findall(cells)]


def test_an_unknown_style_has_lines_but_no_fill() -> None:
    parts = _parts(UNKNOWN)
    assert set(parts) == {"wholeTbl"}
    assert parts["wholeTbl"]["fill"] is None
    assert set(parts["wholeTbl"]["bd"]) == {"left", "right", "top", "bottom", "insideH"}
    assert {line["c"] for line in parts["wholeTbl"]["bd"].values()} == {"tx1"}


def test_medium_style_1_has_no_lines_between_columns() -> None:
    for style_id, accent in MEDIUM_STYLE_1.items():
        parts = _parts(style_id)
        assert "insideV" not in parts["wholeTbl"]["bd"]
        assert parts["wholeTbl"]["bd"]["insideH"]["c"] == accent
        assert parts["wholeTbl"]["fill"]["c"] == "lt1"
        assert parts["firstRow"]["fill"]["c"] == accent


def test_known_styles_are_as_before() -> None:
    assert _parts(DEFAULT_STYLE)["wholeTbl"]["fill"]["c"] == "accent1|20000"
    assert "insideV" in _parts(TABLE_GRID)["wholeTbl"]["bd"]
    assert _parts(NO_STYLE_NO_GRID)["wholeTbl"]["bd"] == {}
    assert _parts("") is None


def test_a_style_of_the_file_alone_is_not_laid_out_again() -> None:
    assert restyle({"style_id": UNKNOWN, "rows": [], "cols": []}) is False


@pytest.mark.parametrize(("key", "side"), [("gs", "r"), ("rs", "b")])
def test_a_merged_cell_at_the_edge_has_the_outer_line(key: str, side: str) -> None:
    rows = [{"cells": [{}, {}]}, {"cells": [{}, {}]}]
    rows[0]["cells"][0][key] = 2
    outer, inner = {"c": "red", "w": 1.0}, {"c": "blue", "w": 1.0}
    lines = {s: outer for s in ("left", "right", "top", "bottom")}
    lines |= {"insideH": inner, "insideV": inner}
    apply_table_style(rows, 2, {"wholeTbl": {"bd": lines}}, {})
    corner = rows[0]["cells"][0]["bd"]
    assert corner[side]["c"] == "red"
    assert corner[{"r": "b", "b": "r"}[side]]["c"] == "blue"
