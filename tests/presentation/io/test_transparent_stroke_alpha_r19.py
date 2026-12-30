# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1303: gradient outlines and see-through text keep their transparency, shown and saved."""

from __future__ import annotations

import copy

import pytest
from PySide6.QtCore import Qt

from atboffice.modules.presentation.commands.tables import set_cell_text
from atboffice.modules.presentation.dialogs.format_shape import FormatShapeDialog
from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.io.pptx_table_styles import _remove_text_style
from atboffice.modules.presentation.io.xml_utils import line_to_xml
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.shape import Fill, Line, Shape
from atboffice.modules.presentation.models.text import Paragraph, TextBody, TextRun
from atboffice.modules.presentation.views.shape_item import ShapeGraphicsItem
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from atboffice.ui.shell import lectern_font_tools
from atboffice.ui.shell.lectern_commands import LecternCommands
from tests.presentation.pptx_r9_helpers import NS, fixture, load, names, part, save, with_parts

DECK = "tdf149588_transparentSolidFill"
STOPS = [{"p": 0.0, "c": "#FF0000", "a": 1.0}, {"p": 1.0, "c": "#0000FF", "a": 0.0}]


def _moved(pres: Presentation) -> Presentation:
    """Every shape moved a little, so that saving writes each of them anew."""

    def move(shapes: list[Shape]) -> None:
        for shape in shapes:
            shape.x += 1.0
            move(shape.kids or [])

    move(pres.slides[0].shapes)
    return pres


def _runs(pres: Presentation) -> dict[str, TextRun]:
    return {
        sh.name: sh.text.paragraphs[0].runs[0]
        for sh in pres.slides[0].shapes
        if sh.text and not sh.text.is_empty()
    }


def test_changed_shapes_are_saved_with_their_gradients_and_opacity() -> None:
    data = save(_moved(load(DECK)))
    assert names(fixture(DECK)) <= names(data)
    before, after = part(fixture(DECK)), part(data)

    def gradients(slide) -> list[list[tuple[str, str]]]:
        found = slide.iterfind(".//a:ln/a:gradFill", NS)
        return [[(el.tag, str(dict(el.attrib))) for el in fill.iter()] for fill in found]

    assert len(gradients(before)) == 2 and gradients(after) == gradients(before)
    path = ".//a:rPr/a:solidFill//a:alpha"
    assert [a.get("val") for a in after.iterfind(path, NS)] == ["0", "0", "20000"]


def test_the_ribbon_is_hidden_and_the_faint_word_is_faint(qapp) -> None:
    pres = load(DECK)
    runs = _runs(pres)
    assert (runs["TextBox 39"].alpha, runs["TextBox 40"].alpha) == (0.0, 0.2)
    image = render_slide_high_fidelity(pres.slides[0], pres, 640, 360)
    reds = brightest = 0
    for x in range(0, 640, 2):
        for y in range(200, 360, 2):  # below the two orange words
            color = image.pixelColor(x, y)
            reds += color.red() > color.blue() + 60
            brightest = max(brightest, color.lightness())
    assert reds == 0 and brightest < 60


def _pen(line: Line):
    item = ShapeGraphicsItem(Shape(id="s", w=100, h=50, line=line))
    return item._build_line_pen(line, (100.0, 50.0))


def test_a_gradient_pen_has_the_stops_and_the_other_looks_of_the_line(qapp) -> None:
    line = Line(width=6.0, cap="rnd", dash="dash")
    line.set_gradient(Fill.gradient(copy.deepcopy(STOPS), angle=0.0))
    pen = _pen(line)
    stops = pen.brush().gradient().stops()
    assert [(pos, c.name(), c.alpha()) for pos, c in stops] == [
        (0.0, "#ff0000", 255),
        (1.0, "#0000ff", 0),
    ]
    assert pen.widthF() == 6.0 and pen.capStyle() == Qt.PenCapStyle.RoundCap
    assert pen.color().name() == "#0000ff"  # what an arrowhead is painted with
    assert _pen(Line(color="#00FF00")).brush().style() == Qt.BrushStyle.SolidPattern


def test_a_gradient_line_survives_a_copy_and_a_plain_colour_replaces_it() -> None:
    line = Line(width=2.0)
    line.set_gradient(Fill.gradient(copy.deepcopy(STOPS), angle=90.0))
    again = Line.from_dict(line.to_dict())
    assert again == line
    xml = line_to_xml(again)
    assert "<a:gradFill" in xml and '<a:alpha val="0"/>' in xml
    again.set_color("#123456")
    assert again.grad is None and "gradFill" not in line_to_xml(again)
    assert "123456" in line_to_xml(again) and "alpha" not in line_to_xml(again)


@pytest.mark.parametrize("markup", ["<oops", "<a/>", 5])
def test_bad_gradient_markup_from_the_clipboard_is_left_out(markup) -> None:
    line = Line()
    line.set_gradient(Fill.gradient(copy.deepcopy(STOPS)))
    data = {**line.to_dict(), "grad_xml": markup}
    assert Line.from_dict(data).grad_xml == ""


def test_format_shape_keeps_the_gradient_until_another_colour_is_chosen(qapp) -> None:
    line = Line(width=2.0)
    line.set_gradient(Fill.gradient(copy.deepcopy(STOPS)))
    shape = Shape(id="s", w=100, h=50, line=line)
    dialog = FormatShapeDialog([shape])
    dialog.apply_changes()
    assert shape.line.grad is not None
    dialog.color_lines_tab.line_color_btn.set_color("#00AA00")
    dialog.apply_changes()
    assert shape.line.grad is None and shape.line.color.upper() == "#00AA00"
    dialog.deleteLater()


def test_editing_the_text_keeps_its_opacity_and_a_new_colour_is_opaque(qapp) -> None:
    from atboffice.modules.presentation.views.slide_canvas import SlideScene

    pres = load(DECK)
    (shape,) = [s for s in pres.slides[0].shapes if s.name == "TextBox 40"]
    scene = SlideScene(slide=pres.slides[0], presentation=pres)
    editor = scene._items_by_id[shape.id].start_text_editing()
    assert editor.to_text_body().paragraphs[0].runs[0].alpha == 0.2
    editor.selectAll()
    editor.set_font_color("#FF0000")
    run = editor.to_text_body().paragraphs[0].runs[0]
    assert (run.color, run.alpha) == ("#FF0000", 1.0)
    editor.cancel_editing()


def test_opacity_is_optional_and_checked_in_stored_runs() -> None:
    assert "a" not in TextRun(text="x", color="tx1").to_dict()
    assert TextRun.from_dict(TextRun(text="x", color="tx1", alpha=0.25).to_dict()).alpha == 0.25
    for bad in (None, "x", 7, float("nan")):
        assert TextRun.from_dict({"t": "x", "a": bad}).alpha == 1.0


def test_the_saved_deck_reads_the_same() -> None:
    again = read_pptx(save(_moved(load(DECK))))
    assert {n: r.alpha for n, r in _runs(again).items()} == {
        n: r.alpha for n, r in _runs(load(DECK)).items()
    }


def _faint() -> TextBody:
    return TextBody(paragraphs=[Paragraph(runs=[TextRun(text="x", color="#FF0000", alpha=0.2)])])


def test_the_font_dialog_gives_an_opaque_colour() -> None:
    new = lectern_font_tools.props_of(TextRun(text="x", color="#0000FF"))
    values = lectern_font_tools.run_values(["color"], new)
    assert (values["color"], values["alpha"]) == ("#0000FF", 1.0)
    assert "alpha" not in lectern_font_tools.run_values(["b"], new)


def test_the_format_painter_and_new_cell_text_take_the_opacity_along() -> None:
    shape = Shape(id="s", text=_faint())
    assert LecternCommands._first_run_format(shape)["alpha"] == 0.2
    table = {"cols": [100.0], "rows": [{"h": 30.0, "cells": [{"tx": _faint()}]}]}
    set_cell_text(table, 0, 0, "new")
    (run,) = table["rows"][0]["cells"][0]["tx"].paragraphs[0].runs
    assert (run.text, run.color, run.alpha) == ("new", "#FF0000", 0.2)


def test_text_that_loses_the_colour_of_a_table_style_is_opaque() -> None:
    body = _faint()
    _remove_text_style(body, {"color": "#FF0000"})
    run = body.paragraphs[0].runs[0]
    assert (run.color, run.alpha) == (None, 1.0)


def test_an_opacity_that_is_no_number_does_not_hide_the_text() -> None:
    slide = "ppt/slides/slide1.xml"
    data = with_parts(
        fixture(DECK),
        {slide: lambda xml: xml.replace(b'<a:alpha val="20000"/>', b'<a:alpha val="?"/>')},
    )
    assert _runs(read_pptx(data))["TextBox 40"].alpha == 1.0
