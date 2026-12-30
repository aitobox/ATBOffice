# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Cell sides of ``val="none" sz="0"`` leave the borders the table states (#1299)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.layout.table_layout import (
    TableLayout,
    layout_table,
    resolve_cell_borders,
)
from atboffice.modules.writer.models.document import Table
from atboffice.modules.writer.models.properties import BorderProperties
from tests.modules.writer._word_r18 import docx, saved_part

SIDES = ("top", "left", "bottom", "right", "insideH", "insideV")
STATED = "".join(
    f'<w:{side} w:val="single" w:sz="4" w:space="0" w:color="auto"/>' for side in SIDES
)
RED = "".join(f'<w:{side} w:val="single" w:sz="8" w:color="FF0000"/>' for side in SIDES)
STYLE = (
    '<w:style xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
    'w:type="table" w:styleId="Red"><w:name w:val="Red"/>'
    f"<w:tblPr><w:tblBorders>{RED}</w:tblBorders></w:tblPr></w:style>"
)


def _side(name: str, val: str = "none", size: str = ' w:sz="0"') -> str:
    return f'<w:{name} w:val="{val}"{size} w:space="0" w:color="auto"/>'


def _row(sides: str) -> str:
    return (
        f'<w:tr><w:tc><w:tcPr><w:tcW w:w="2394" w:type="dxa"/><w:tcBorders>{sides}</w:tcBorders>'
        '<w:shd w:val="clear" w:color="auto" w:fill="00FF00"/></w:tcPr><w:p/></w:tc></w:tr>'
    )


def _layout(tmp_path: Path, *rows: str, stated: str = STATED) -> tuple[Any, TableLayout]:
    borders = f"<w:tblBorders>{stated}</w:tblBorders>" if stated else ""
    body = (
        f'<w:tbl><w:tblPr><w:tblStyle w:val="Red"/><w:tblW w:w="0" w:type="auto"/>{borders}'
        f'</w:tblPr><w:tblGrid><w:gridCol w:w="2394"/></w:tblGrid>{"".join(map(_row, rows))}'
        "</w:tbl><w:p/>"
    )
    doc = read_docx(docx(tmp_path / "table.docx", body, styles=STYLE))
    table = next(block for block in doc.main.blocks if isinstance(block, Table))
    return doc, layout_table(table, container_width=400.0, doc=doc)


def _seen(layout: TableLayout, row: int) -> dict[str, tuple[str, str]]:
    borders = layout.rows[row].cells[0].borders
    return {side: (borders[side].val, borders[side].color) for side in SIDES[:4]}


def test_all_sides_of_the_table_are_drawn(qapp: Any, tmp_path: Path) -> None:
    """The two rows of the file the issue names."""
    first = _side("bottom") + _side("right")
    second = _side("top") + _side("bottom") + _side("right")
    doc, layout = _layout(tmp_path, first, second)
    black = dict.fromkeys(SIDES[:4], ("single", "auto"))
    assert _seen(layout, 0) == _seen(layout, 1) == black
    assert saved_part(doc, "word/document.xml").count(b'w:val="none" w:sz="0"') == 5


@pytest.mark.parametrize(("val", "size"), [("nil", ' w:sz="0"'), ("nil", ""), ("none", "")])
def test_other_empty_sides_still_hide_them(qapp: Any, tmp_path: Path, val: str, size: str) -> None:
    _doc, layout = _layout(tmp_path, _side("right", val, size))
    assert _seen(layout, 0)["right"][0] == val
    assert _seen(layout, 0)["left"][0] == "single"


def test_the_borders_of_a_style_alone_stay_hidden(qapp: Any, tmp_path: Path) -> None:
    _doc, layout = _layout(tmp_path, _side("right"), stated="")
    assert _seen(layout, 0)["right"][0] == "none"
    assert _seen(layout, 0)["left"][0] == "single"


def test_a_table_that_states_no_line_shows_none(qapp: Any, tmp_path: Path) -> None:
    _doc, layout = _layout(tmp_path, _side("right"), stated=_side("right", "nil"))
    assert _seen(layout, 0)["right"][0] == "none"


def test_a_pen_without_a_line_removes_a_border() -> None:
    """Quire's own pen of no line keeps its width, so what it draws over goes."""
    table = {side: BorderProperties(val="single") for side in SIDES}
    own = {"right": BorderProperties(val="none", sz=0.5)}
    borders = resolve_cell_borders(table, own, 0, 0, 1, 1, 1, 1, direct_borders=table)
    assert (borders["right"].val, borders["left"].val) == ("none", "single")
