# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1332: WordArt is saved as the file had it, and is as wide as in PowerPoint."""

from __future__ import annotations

import dataclasses

import pytest

from atboffice.modules.presentation.io.writer_text import paragraph_to_xml, run_props_to_xml
from atboffice.modules.presentation.models.text import Paragraph, TextRun, outline_from_dict
from atboffice.modules.presentation.views.shape_item import ShapeGraphicsItem
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from atboffice.modules.presentation.views.text_editor import ShapeTextEditorItem
from atboffice.utils import font_registry
from tests.presentation.pptx_r9_helpers import NS, add_textbox, fixture, load, names, part, save

DECK = "tdf139618_ThemeColorTransparency"


def _saved(pres):
    add_textbox(pres)
    data = save(pres)
    return data, part(data).findall(".//p:sp", NS)


def _ink(pres, rows: range) -> tuple[int, int]:
    """The first and last column with letters, on a slide 1246 pixels wide."""
    image = render_slide_high_fidelity(pres.slides[0], pres, 1246, 831)
    columns = [
        x for x in range(120, 775) if any(image.pixelColor(x, y).lightness() < 243 for y in rows)
    ]
    return min(columns), max(columns)


def test_the_run_is_saved_as_it_was(qapp) -> None:
    data, shapes = _saved(load(DECK))
    paragraph = shapes[0].find(".//a:p", NS)
    line = paragraph.find("a:r/a:rPr/a:ln", NS)
    assert line.get("w") == "108000"
    assert not line.find("a:miter", NS).attrib
    assert paragraph.find("a:r/a:rPr/a:latin", NS).get("typeface") == "Arial Black"
    assert paragraph.find("a:r/a:rPr/a:cs", NS) is None
    assert paragraph.find("a:endParaRPr", NS) is None
    assert paragraph.find("a:r/a:t", NS).text == "Happy "
    # The second box says how its paragraph ends.
    assert shapes[1].find(".//a:p/a:endParaRPr", NS).get("sz") == "9600"
    assert names(fixture(DECK)) <= names(data)


def test_editing_the_text_keeps_what_the_file_said(qapp) -> None:
    pres = load(DECK)
    shape = pres.slides[0].shapes[0]
    shape.text = ShapeTextEditorItem(ShapeGraphicsItem(shape)).to_text_body()
    _data, shapes = _saved(pres)
    paragraph = shapes[0].find(".//a:p", NS)
    assert paragraph.find("a:r/a:rPr/a:cs", NS) is None
    assert paragraph.find("a:endParaRPr", NS) is None
    assert not paragraph.find("a:r/a:rPr/a:ln/a:miter", NS).attrib


def test_the_letters_leave_room_for_the_space_after_them(qapp) -> None:
    # PowerPoint 2010 has them from 135 to 703, its shape goes on to 749.
    left, right = _ink(load(DECK), range(60, 420, 4))
    assert left == pytest.approx(135, abs=3)
    assert right == pytest.approx(703, abs=8)


def test_without_the_space_they_fill_the_shape(qapp) -> None:
    pres = load(DECK)
    run = pres.slides[0].shapes[0].text.paragraphs[0].runs[0]
    run.text = "Happy"
    assert _ink(pres, range(60, 420, 4))[1] > 745


def test_a_stand_in_for_arial_black_is_as_wide(qapp) -> None:
    if font_registry.stand_in_stretch("Arial Black") == 100:
        pytest.skip("Arial Black is installed, or nothing with the widths of Arial")
    # Inside the frame, which PowerPoint fills from 158 to 747.
    left, right = _ink(load(DECK), range(600, 690, 3))
    assert (left, right) == (pytest.approx(158, abs=6), pytest.approx(747, abs=6))


def test_only_a_missing_black_face_is_stretched(qapp, monkeypatch) -> None:
    monkeypatch.setattr(font_registry, "slide_font_families", lambda f: [f, "Liberation Sans"])
    monkeypatch.setattr(font_registry, "scan_system_fonts", lambda: ["Liberation Sans"])
    assert font_registry.stand_in_stretch("Arial Black") == 113
    assert font_registry.stand_in_stretch("Arial") == font_registry.stand_in_stretch(None) == 100
    monkeypatch.setattr(font_registry, "scan_system_fonts", lambda: ["Arial Black"])
    assert font_registry.stand_in_stretch("Arial Black") == 100


def test_another_font_is_for_complex_scripts_too() -> None:
    run = TextRun(text="x", font="Arial Black", cs_latin="Arial Black")
    assert "<a:cs" not in run_props_to_xml(run)
    assert '<a:cs typeface="David"/>' in run_props_to_xml(dataclasses.replace(run, font_cs="David"))
    assert '<a:cs typeface="Arial"/>' in run_props_to_xml(dataclasses.replace(run, font="Arial"))
    assert '<a:cs typeface="Arial"/>' in run_props_to_xml(TextRun(text="x", font="Arial"))
    copied = TextRun.from_dict(dataclasses.replace(run, font_cs="David").to_dict())
    assert (copied.cs_latin, copied.font_cs) == ("Arial Black", "David")


def test_an_end_is_written_where_there_is_nothing_else() -> None:
    absent = {"absent": True}
    assert "endParaRPr" not in paragraph_to_xml(Paragraph(runs=[TextRun("x")], end_props=absent))
    assert "endParaRPr" in paragraph_to_xml(Paragraph(runs=[TextRun("")], end_props=absent))
    assert "endParaRPr" in paragraph_to_xml(Paragraph(end_props=absent))
    assert "endParaRPr" in paragraph_to_xml(Paragraph(runs=[TextRun("x")]))


def test_a_new_mitred_outline_has_the_limit_of_office() -> None:
    outline = outline_from_dict({"w": 1.0, "color": "#FF0000", "join": "miter"})
    assert '<a:miter lim="800000"/>' in run_props_to_xml(TextRun(text="x", outline=outline))
    outline = outline_from_dict({**outline, "lim": "400000"})
    assert '<a:miter lim="400000"/>' in run_props_to_xml(TextRun(text="x", outline=outline))
