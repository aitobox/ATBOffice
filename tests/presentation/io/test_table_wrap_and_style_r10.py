# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1077: wrapped table text raises its row; table fill and explicit ``b="0"`` are kept."""

from __future__ import annotations

import io
import zipfile
from typing import Any

import pytest
from PySide6.QtCore import QPointF

from atboffice.modules.presentation.io import pptx_table_styles as tstyles
from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.io.source_cells import table_property_extras
from atboffice.modules.presentation.io.table_row_heights import (
    grow_rows_to_fit_text,
    stored_row_height,
)
from atboffice.modules.presentation.io.writer_text import run_props_to_xml
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.models.text import Paragraph, TextBody, TextRun
from atboffice.modules.presentation.tools import table_ops
from atboffice.modules.presentation.views.shape_item import ShapeGraphicsItem
from atboffice.modules.presentation.views.text_editor import (
    ShapeTextEditorItem,
    measure_text_body_height,
)
from atboffice.vfs import etree as ET
from tests.presentation.pptx_r9_helpers import (
    CRAFT,
    NS,
    SLIDE,
    add_textbox,
    edited,
    load,
    part,
    save,
)

DECK = "tdf149785"
LONG = "several words that need a few lines"


def _table(pres) -> dict[str, Any]:
    return next(s.tbl for s in pres.slides[0].shapes if s.tbl)


def _cell(text: str, size: float = 10.0, **extra: Any) -> dict[str, Any]:
    body = TextBody(paragraphs=[Paragraph(runs=[TextRun(text=text, size=size, font="Arial")])])
    return {"tx": body, "mar": [5.0, 2.0, 5.0, 2.0], **extra}


def _grown(cells: list[dict[str, Any]], cols: list[float], width: float = 0.0) -> float:
    rows = [{"h": 10.0, "cells": cells}]
    grow_rows_to_fit_text(rows, {}, {}, cols, width)
    return rows[0]["h"]


def test_the_header_row_holds_its_wrapped_text(qapp) -> None:
    tbl = _table(load(DECK))
    row = tbl["rows"][1]
    assert row["h"] == pytest.approx(40, abs=2)  # 40 pt in PowerPoint; 28 pt in the file
    for col, cell in enumerate(row["cells"]):
        if cell.get("vm") or cell.get("hm"):
            continue
        left, top, right, bottom = cell["mar"]
        text = measure_text_body_height(cell["tx"], tbl["cols"][col] - left - right)
        assert text + top + bottom <= row["h"] + 0.5
    # The other rows are stored tall enough.
    heights = [r["h"] for r in tbl["rows"][2:]]
    assert heights == pytest.approx([stored_row_height(r) for r in tbl["rows"][2:]], abs=0.5)


def test_the_raised_row_is_saved_as_it_was_stored(qapp) -> None:
    before, after, _data = edited(DECK)
    old = [int(r.get("h")) for r in before.iter(f"{{{NS['a']}}}tr")]
    new = [int(r.get("h")) for r in after.iter(f"{{{NS['a']}}}tr")]
    assert new == pytest.approx(old, abs=130)
    pres = load(DECK)
    _table(pres)["rows"][1]["h"] = 70.0  # dragged by the user
    add_textbox(pres)
    rows = list(part(save(pres)).iter(f"{{{NS['a']}}}tr"))
    assert int(rows[1].get("h")) == 70 * 12700


def test_the_table_fill_is_saved() -> None:
    _before, after, data = edited(DECK)
    for slide in (after, part(save(read_pptx(io.BytesIO(data))))):
        props = slide.find(".//a:tblPr", NS)
        assert [ET.QName(el).localname for el in props] == ["solidFill", "tableStyleId"]
        assert props.find("a:solidFill/a:srgbClr", NS).get("val") == "39897A"
        assert props.get("firstRow") == "1"


def test_table_extras_keep_their_schema_order() -> None:
    xml = (
        f'<a:tblPr xmlns:a="{NS["a"]}" xmlns:r="{NS["r"]}"><a:blipFill><a:blip r:embed="rId4"/>'
        "</a:blipFill><a:effectLst/><a:tableStyleId>{X}</a:tableStyleId><a:extLst/></a:tblPr>"
    )
    pres = load(DECK)
    tbl = _table(pres)
    tbl["pr"] = table_property_extras(ET.fromstring(xml))
    assert not any("rId4" in kept for kept in tbl["pr"])
    props = part(save(pres)).find(".//a:tblPr", NS)
    names = [ET.QName(el).localname for el in props]
    assert names == ["effectLst", "tableStyleId", "extLst"]


def test_header_text_that_says_it_is_not_bold_stays_so() -> None:
    before, after, data = edited(DECK)

    def weights(slide: ET.Element) -> list[tuple[str, str | None]]:
        runs = slide.findall(".//a:tc//a:r", NS)
        said = [(r.findtext("a:t", "", NS), r.find("a:rPr", NS).get("b")) for r in runs]
        return [(text, bold) for text, bold in said if text.strip()]

    assert weights(after) == weights(before)
    assert ("Symantec", "0") in weights(after)
    header = _table(read_pptx(io.BytesIO(data)))["rows"][0]["cells"]
    runs = [r for c in header for p in c["tx"].paragraphs for r in p.runs if r.text.strip()]
    assert runs and not any(r.bold for r in runs)


def test_a_table_style_only_turns_on_what_a_run_leaves_open() -> None:
    plain, off = TextRun(text="a"), TextRun(text="b", bold_off=True)
    cell = {"tx": TextBody(paragraphs=[Paragraph(runs=[plain, off])])}
    tbl = {"cols": [50.0], "rows": [{"h": 20.0, "cells": [cell]}]}
    tstyles.style_new_table(tbl)
    assert (plain.bold, off.bold) == (True, False)
    assert ' b="0"' in run_props_to_xml(off)
    assert " b=" not in run_props_to_xml(TextRun(text="c"))
    off.bold = True  # made bold by the user
    assert ' b="1"' in run_props_to_xml(off)


def test_not_bold_survives_copying_and_editing(qapp) -> None:
    run = TextRun(text="plain", size=12.0, bold_off=True)
    assert TextRun.from_dict(run.to_dict()).bold_off
    shape = Shape(id="s", type="text", text=TextBody(paragraphs=[Paragraph(runs=[run])]))
    editor = ShapeTextEditorItem(ShapeGraphicsItem(shape))
    assert editor.to_text_body().paragraphs[0].runs[0].bold_off


def test_wrapping_follows_spans_margins_and_the_drawn_width(qapp) -> None:
    one = _grown([_cell("one")], [60.0])
    assert one == pytest.approx(16.0)  # 10 pt x 1.2 and the margins
    assert _grown([_cell(LONG)], [60.0]) >= one + 24
    # Merged with the next column, or in a table drawn wider than its grid, it has room.
    spanned = [_cell(LONG, gs=2), _cell("", hm=True)]
    assert _grown(spanned, [60.0, 400.0]) == pytest.approx(one)
    assert _grown([_cell(LONG)], [60.0], 600.0) == pytest.approx(one)
    assert _grown([_cell(LONG, rs=2)], [60.0]) == 10.0
    wide = _cell(LONG)
    wide["mar"] = [5.0, 2.0, 25.0, 2.0]
    assert _grown([wide], [60.0]) > _grown([_cell(LONG)], [60.0])


def test_line_breaks_and_spacing_count(qapp) -> None:
    cell = _cell("a\nb\nc")
    assert _grown([cell], [200.0]) == pytest.approx(3 * 12 + 4)
    cell["tx"].paragraphs[0].props["lnSpc"] = {"pct": 150.0}
    assert _grown([cell], [200.0]) == pytest.approx(3 * 18 + 4)
    cell["tx"].paragraphs[0].props["lnSpc"] = {"pts": 20.0}
    assert _grown([cell], [200.0]) == pytest.approx(3 * 20 + 4)


def test_a_row_without_a_loaded_height_is_saved_as_it_is() -> None:
    assert stored_row_height({"h": 33.0}) == 33.0
    assert stored_row_height({}) == 30.0
    assert stored_row_height({"h": 44.0, "read_h": [20.0, 44.0]}) == 20.0
    assert stored_row_height({"h": 22.0, "read_h": [20.0, 44.0]}) == 22.0


def _low_frame_deck() -> bytes:
    """The deck with a frame, and a header row, too low for the wrapped text."""
    (source,) = CRAFT.glob(f"*{DECK}.pptx")
    out = io.BytesIO()
    with zipfile.ZipFile(source) as src, zipfile.ZipFile(out, "w") as dst:
        for name in src.namelist():
            data = src.read(name)
            if name == SLIDE:
                assert b'cy="3368360"' in data
                data = data.replace(b'cy="3368360"', b'cy="2990368"')
            dst.writestr(name, data)
    return out.getvalue()


def test_the_frame_holds_the_raised_rows(qapp) -> None:
    pres = read_pptx(io.BytesIO(_low_frame_deck()))
    shape = next(s for s in pres.slides[0].shapes if s.tbl)
    rows = table_ops.table_height(shape.tbl)
    assert shape.h == pytest.approx(rows)
    item = ShapeGraphicsItem(shape)
    last = QPointF(20.0, rows - 5.0)  # in the last row
    assert item.boundingRect().contains(last) and item.shape().contains(last)
    assert table_ops.hit_test(shape.tbl, shape.w, last.x(), last.y())[0] == 6

    frame = ".//p:graphicFrame/p:xfrm/a:ext"
    add_textbox(pres)
    assert int(part(save(pres)).find(frame, NS).get("cy")) == pytest.approx(2990368, abs=130)
    shape.h += 20.0  # changed by the user
    assert int(part(save(pres)).find(frame, NS).get("cy")) == pytest.approx(shape.h * 12700, abs=1)
