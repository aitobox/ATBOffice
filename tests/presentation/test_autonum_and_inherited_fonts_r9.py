# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1042: list numbers go on past a plain paragraph, and inherited fonts stay inherited."""

from __future__ import annotations

import pytest

from atboffice.modules.presentation.models.text import Paragraph, TextRun
from atboffice.modules.presentation.views.text_editor import (
    compute_paragraph_prefixes,
)
from atboffice.vfs import etree as ET
from tests.presentation.pptx_r9_helpers import NS, add_textbox, edited, load, part, save

DECK = "tdf173712"
#: The numbers PowerPoint 2010 shows, box by box; "" is a paragraph without one.
EXPECTED = {
    "A": ["2.", "3.", "4.", "5."],
    "B": ["1.", "2.", "5.", "6."],
    "C": ["2.", "3.", "4.", "5."],
    "D": ["1.", "2.", "3.", "4."],
    "E": ["2.", "3.", "", "2.", "3."],
    "F": ["2.", "3.", "", "2.", "3."],
    "G": ["1.", "2.", "I.", "II."],
    "H": ["3.", "4.", "a.", "b.", "5.", "a.", "6."],
    "I": ["1.", "2.", "3.", "2.", "2.", "3."],
    "J": ["2.", "3.", "", "4.", "5."],
    "K": ["1.", "a.", "b.", "", "a.", "2."],
    "L": ["2.", "2.", "3.", "2.", "3."],
    "M": ["2.", "3.", "", "2.", "3."],
    "N": ["2.", "3.", "1.", "2."],
    "O": ["5.", "6.", "2.", "3."],
    "R": ["1.", "2.", "", "1.", "2."],
}


def test_every_box_is_numbered_as_in_powerpoint() -> None:
    shown = {}
    for shape in load(DECK).slides[0].shapes:
        prefixes = compute_paragraph_prefixes(shape.text.paragraphs)
        shown[shape.text.paragraphs[0].plain_text[0]] = [text for _kind, text in prefixes[1:]]
    assert shown == EXPECTED


def test_the_editor_numbers_like_the_slide(qapp, monkeypatch) -> None:
    from PySide6.QtGui import QImage, QPainter

    from atboffice.modules.presentation.views import text_editor
    from atboffice.modules.presentation.views.shape_item import ShapeGraphicsItem

    seen: list[str] = []
    real = text_editor.format_bullet_number
    monkeypatch.setattr(
        text_editor,
        "format_bullet_number",
        lambda n, scheme=None: seen.append(real(n, scheme)) or seen[-1],
    )
    shape = next(s for s in load(DECK).slides[0].shapes if s.name.endswith("J"))
    editor = text_editor.ShapeTextEditorItem(ShapeGraphicsItem(shape))
    editor.load_from_text_body(shape.text)
    seen.clear()
    image = QImage(400, 300, QImage.Format.Format_RGB32)
    painter = QPainter(image)
    editor.paint(painter, None)
    painter.end()
    assert seen == ["2.", "3.", "4.", "5."]


@pytest.fixture(scope="module")
def slides():
    return edited(DECK)


def test_inherited_fonts_are_not_written(slides) -> None:
    boxes = slides[1].findall(".//p:sp", NS)[:-1]
    assert len(boxes) == len(EXPECTED)
    for box in boxes:
        assert box.find(".//a:latin", NS) is None
        assert box.find(".//a:cs", NS) is None


def test_number_fonts_and_no_autofit_are_kept(slides) -> None:
    before, after, _data = slides
    for path in (".//a:pPr/a:buFont", ".//a:bodyPr/a:noAutofit"):
        kept = [ET.tostring(el, with_tail=False) for el in after.findall(path, NS)]
        assert kept == [ET.tostring(el, with_tail=False) for el in before.findall(path, NS)]
        assert kept
    order = [ET.QName(el).localname for el in after.find(".//a:pPr[a:buAutoNum]", NS)]
    assert order.index("buFont") < order.index("buAutoNum")


def test_a_font_set_since_is_written() -> None:
    pres = load(DECK)
    run = pres.slides[0].shapes[0].text.paragraphs[1].runs[0]
    run.font = "Georgia"
    fonts = [el.get("typeface") for el in part(save(pres)).iterfind(".//a:latin", NS)]
    assert set(fonts) == {"Georgia"}


def test_text_edited_in_place_keeps_following_the_theme(qapp) -> None:
    from atboffice.modules.presentation.views.shape_item import ShapeGraphicsItem
    from atboffice.modules.presentation.views.text_editor import ShapeTextEditorItem

    pres = load(DECK)
    shape = pres.slides[0].shapes[0]
    editor = ShapeTextEditorItem(ShapeGraphicsItem(shape))
    editor.load_from_text_body(shape.text)
    editor.textCursor().insertText(" more")
    shape.text = editor.to_text_body()
    box = part(save(pres)).find(".//p:sp", NS)
    assert "".join(t.text for t in box.iterfind(".//a:t", NS)).endswith("more")
    assert box.find(".//a:latin", NS) is None
    assert box.find(".//a:bodyPr/a:noAutofit", NS) is not None
    assert box.find(".//a:buFont", NS).get("typeface") == "+mj-lt"


def test_a_slide_on_another_design_states_its_fonts() -> None:
    pres = load(DECK)
    add_textbox(pres)
    shown = pres.slides[0].shapes[0].text.paragraphs[1].runs[0].font
    pres.apply_design("default")
    latin = part(save(pres)).find(".//p:sp//a:latin", NS)
    assert latin.get("typeface") == shown


def test_a_symbol_bullet_keeps_its_font_and_letter() -> None:
    pres = load("tdf123090")
    add_textbox(pres)
    root = part(save(pres))
    p_pr = root.find(".//a:pPr[a:buChar]", NS)
    assert p_pr.find("a:buFont", NS).get("typeface") == "Wingdings"
    assert p_pr.find("a:buChar", NS).get("char") == "n"


def test_another_bullet_does_not_take_the_old_font() -> None:
    pres = load("tdf123090")
    para = next(
        p
        for row in pres.slides[0].shapes[0].tbl["rows"]
        for cell in row["cells"]
        for p in cell["tx"].paragraphs
        if p.props.get("bu", {}).get("t") == "char"
    )
    para.props["bu"]["ch"] = "•"
    p_pr = part(save(pres)).find(".//a:pPr[a:buChar]", NS)
    assert p_pr.find("a:buFont", NS).get("typeface") == "Arial"
    assert p_pr.find("a:buChar", NS).get("char") == "•"


def test_a_plain_paragraph_at_the_same_level_still_restarts_the_list() -> None:
    number = {"t": "auto", "scheme": "arabicPeriod"}
    paras = [
        Paragraph(props={"bu": dict(number)} if numbered else {}, runs=[TextRun(text="x")])
        for numbered in (True, True, False, True)
    ]
    assert [text for _k, text in compute_paragraph_prefixes(paras)] == ["1.", "2.", "", "1."]
