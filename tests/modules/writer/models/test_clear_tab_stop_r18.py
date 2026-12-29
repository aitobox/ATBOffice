# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``w:tab w:val="clear"`` takes away the tab stop a style sets (#1268)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from atboffice.modules.writer.dialogs.tabs_dialog import TabsDialog
from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.layout.portions import find_next_tab_stop, layout_paragraph
from atboffice.modules.writer.models.properties import (
    ParagraphProperties,
    SectionProperties,
    TabStop,
)
from atboffice.modules.writer.models.styles import resolve_p_props
from atboffice.modules.writer.views.doc_actions import apply_paragraph_changes
from atboffice.modules.writer.views.rulers.horizontal_ruler import HorizontalRuler
from tests.modules.writer._word_r18 import docx, saved_part

STYLE = (
    '<w:style w:type="paragraph" w:customStyle="1" w:styleId="tabstops"><w:name w:val="tabstops"/>'
    '<w:pPr><w:tabs><w:tab w:val="left" w:leader="dot" w:pos="3402"/>'
    '<w:tab w:val="left" w:pos="5000"/></w:tabs></w:pPr></w:style>'
)
CLEAR = '<w:tab w:val="clear" w:pos="3402"/>'


def _doc(tmp_path: Path, tabs: str) -> Any:
    tabs = f"<w:tabs>{tabs}</w:tabs>" if tabs else ""
    body = (
        f'<w:p><w:pPr><w:pStyle w:val="tabstops"/>{tabs}</w:pPr><w:r><w:t>Tab</w:t></w:r>'
        "<w:r><w:tab/><w:t>demo</w:t></w:r></w:p>"
    )
    return read_docx(docx(tmp_path / "tabs.docx", body, styles=STYLE))


def _demo_x(doc: Any) -> float:
    layout = layout_paragraph(doc.main.blocks[0], 400.0, section_props=SectionProperties(), doc=doc)
    portions = layout.lines[0].portions
    index = next(i for i, p in enumerate(portions) if p.text == "demo")
    return float(sum(p.width for p in portions[:index]))


@pytest.mark.parametrize(
    ("tabs", "x"),
    [
        ("", 170.1),
        (CLEAR, 250.0),
        (CLEAR + '<w:tab w:val="clear" w:pos="5000"/>', 36.0),
        (CLEAR + '<w:tab w:val="left" w:pos="2000"/>', 100.0),
    ],
)
def test_the_tab_goes_to_the_next_stop_left(qapp: Any, tmp_path: Path, tabs: str, x: float) -> None:
    assert _demo_x(_doc(tmp_path, tabs)) == pytest.approx(x, abs=0.1)


def test_resolved_properties_have_no_cleared_stop(qapp: Any, tmp_path: Path) -> None:
    doc = _doc(tmp_path, CLEAR)
    assert [t.pos for t in resolve_p_props(doc, doc.main.blocks[0]).tabs] == [250.0]
    clear = [TabStop(pos=100.0, align="clear")]
    assert find_next_tab_stop(0.0, 0.0, clear) == (36.0, None)


def test_the_cleared_stop_survives_saving(qapp: Any, tmp_path: Path) -> None:
    saved = saved_part(_doc(tmp_path, CLEAR), "word/document.xml")
    assert CLEAR.encode() in saved


def test_the_tabs_dialog_hides_and_keeps_it(qapp: Any) -> None:
    dialog = TabsDialog(tabs=[TabStop(pos=170.1, align="clear"), TabStop(pos=50.0)])
    assert dialog.list_tabs.count() == 1
    assert [(t.pos, t.align) for t in dialog.get_tabs()] == [(50.0, "left"), (170.1, "clear")]
    dialog.edit_pos.setText("170.1 pt")
    dialog._on_set_clicked()  # a stop of one's own in the same place
    assert [(t.pos, t.align) for t in dialog.get_tabs()] == [(50.0, "left"), (170.1, "left")]


def test_new_stops_from_the_paragraph_dialog_keep_it(qapp: Any, tmp_path: Path) -> None:
    doc = _doc(tmp_path, CLEAR)
    para = doc.main.blocks[0]
    apply_paragraph_changes(
        [para],
        ParagraphProperties(tabs=[TabStop(pos=250.0)]),
        ParagraphProperties(tabs=[TabStop(pos=250.0), TabStop(pos=60.0)]),
    )
    assert _demo_x(doc) == pytest.approx(60.0, abs=0.1)
    assert [t.pos for t in resolve_p_props(doc, para).tabs] == [60.0, 250.0]


def test_the_ruler_shows_no_mark_for_it(qapp: Any, tmp_path: Path) -> None:
    ruler = HorizontalRuler()
    ruler._active_para = _doc(tmp_path, CLEAR + '<w:tab w:val="left" w:pos="2000"/>').main.blocks[0]
    assert [(i, t.pos) for i, t, _rect in ruler._get_tab_rects()] == [(1, 100.0)]


@pytest.mark.parametrize("own_first", [True, False])
def test_an_own_stop_where_one_is_cleared_stays(qapp: Any, tmp_path: Path, own_first: bool) -> None:
    own = '<w:tab w:val="right" w:pos="3402"/>'
    doc = _doc(tmp_path, own + CLEAR if own_first else CLEAR + own)
    tabs = resolve_p_props(doc, doc.main.blocks[0]).tabs
    assert [(t.pos, t.align) for t in tabs] == [(170.1, "right"), (250.0, "left")]
