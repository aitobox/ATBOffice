# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Paragraph tab stops: read, laid out, edited and saved (#887)."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
from PySide6.QtGui import QTextCursor, QTextDocument

from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.io.pptx_text_parser import _tab_position
from atboffice.modules.presentation.io.pptx_writer import write_pptx
from atboffice.modules.presentation.models.text import Paragraph, TabStop, TextBody, TextRun
from atboffice.modules.presentation.views.tab_stops import qt_tab_positions, settle_decimal_tabs
from atboffice.modules.presentation.views.text_editor import ShapeTextEditorItem

DOCS = Path(__file__).parents[2] / "docs/powerpoint"
TABS = DOCS / "craft/openxml-sdk__9454fb86f173__Algn_tab_TabAlignment.pptx"


def _slide_xml(deck: bytes | Path) -> str:
    source = io.BytesIO(deck) if isinstance(deck, bytes) else deck
    with zipfile.ZipFile(source) as zf:
        return zf.read("ppt/slides/slide1.xml").decode()


STOPS = [TabStop(216.0, "l"), TabStop(288.0, "dec"), TabStop(360.0, "ctr"), TabStop(432.0, "r")]


def test_tab_list_is_read_from_a_strict_deck_and_written_back(qapp) -> None:
    pres = read_pptx(TABS)
    paras = [p for s in pres.slides[0].shapes if s.text for p in s.text.paragraphs if p.tab_stops]
    assert [p.tab_stops for p in paras] == [STOPS, STOPS]
    saved = _slide_xml(write_pptx(pres))
    assert saved.count('<a:tab pos="3657600" algn="dec"/>') == 2
    again = Paragraph.from_dict(paras[0].to_dict())
    assert again.tab_stops == STOPS


def test_tab_positions_take_units_and_ignore_nonsense() -> None:
    assert _tab_position("2743200") == 216.0
    assert _tab_position("2in") == 144.0
    assert _tab_position("2.54cm") == pytest.approx(72.0)
    assert TabStop.from_dict({"pos": _tab_position("wide")}) is None
    assert TabStop.from_dict({"pos": 5, "algn": "odd"}) == TabStop(5.0, "l")


def _cursor_x(doc: QTextDocument, index: int) -> float:
    doc.size()
    line = doc.firstBlock().layout().lineForTextPosition(index)
    x = line.cursorToX(index)
    return x[0] if isinstance(x, tuple) else x


@pytest.mark.parametrize("mar_l", [0.0, 40.0])
def test_tab_stops_are_measured_from_the_text_box(qapp, mar_l) -> None:
    doc = QTextDocument()
    doc.setDocumentMargin(0)
    doc.setTextWidth(600)
    cursor = QTextCursor(doc)
    fmt = cursor.blockFormat()
    fmt.setLeftMargin(mar_l)
    fmt.setTabPositions(qt_tab_positions(STOPS, mar_l, 0.0))
    cursor.setBlockFormat(fmt)
    text = "a\tleft\tdec\tmid\tright"
    cursor.insertText(text)
    settle_decimal_tabs(doc)
    assert _cursor_x(doc, text.index("left")) == pytest.approx(216, abs=0.5)
    assert _cursor_x(doc, text.index("\tmid")) == pytest.approx(288, abs=0.5)
    middle = (_cursor_x(doc, text.index("mid")) + _cursor_x(doc, text.index("\tright"))) / 2
    assert middle == pytest.approx(360, abs=0.5)
    assert _cursor_x(doc, len(text)) == pytest.approx(432, abs=0.5)


def test_decimal_tab_lines_up_the_points(qapp) -> None:
    doc = QTextDocument()
    doc.setDocumentMargin(0)
    cursor = QTextCursor(doc)
    fmt = cursor.blockFormat()
    fmt.setTabPositions(qt_tab_positions([TabStop(100.0, "dec")], 0.0, 0.0))
    cursor.setBlockFormat(fmt)
    cursor.insertText("\t1234.5")
    settle_decimal_tabs(doc)
    assert _cursor_x(doc, 5) == pytest.approx(100, abs=2)


def test_tab_after_a_bullet_leads_to_the_margin(qapp) -> None:
    lead, stop = qt_tab_positions(
        [TabStop(50.0), TabStop(120.0)], mar_l=58.5, indent=-22.5, bullet_prefix=True
    )
    assert lead.position == 22.5  # from the bullet at 36 to the text at 58.5
    assert stop.position == 84.0


def test_tab_stops_survive_editing_the_text(qapp) -> None:
    from atboffice.modules.presentation.models.shape import Shape
    from atboffice.modules.presentation.views.shape_item import ShapeGraphicsItem

    para = Paragraph(runs=[TextRun(text="a\tb", size=18)])
    para.tab_stops = STOPS
    shape = Shape(id="s", w=600, h=60, text=TextBody(paragraphs=[para]))
    item = ShapeGraphicsItem(shape)
    editor = ShapeTextEditorItem(item)
    assert editor.to_text_body().paragraphs[0].tab_stops == STOPS
