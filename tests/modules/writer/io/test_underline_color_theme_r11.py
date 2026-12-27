# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The colour of an underline is kept and drawn (w:u/@w:color and its theme colour, #1106)."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtGui import QColor

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.layout.portions import decompose_paragraph_to_portions
from atboffice.modules.writer.models.document import Document, Paragraph, TextItem, reindex
from atboffice.modules.writer.models.properties import RevisionStamp, RunProperties
from atboffice.modules.writer.models.styles import merge_r_props
from atboffice.modules.writer.views.canvas_view import WriterCanvasView
from atboffice.modules.writer.views.caret_controller import DocPos, Selection
from atboffice.vfs import etree as ET

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
CRAFT = Path(__file__).parents[3] / "docs/word/craft"
FIXTURE = CRAFT / "libreoffice__57db90157e87__Test_CharUnderlineThemeColor.docx"
GOLD = {"val": "single", "color": "C49A00", "themeColor": "accent1", "themeShade": "BF"}


def _with_underline(attrs: str) -> bytes:
    """The fixture with other attributes on its ``w:u`` elements."""
    out = io.BytesIO()
    old = b'<w:u w:val="single" w:color="C49A00" w:themeColor="accent1" w:themeShade="BF"/>'
    with zipfile.ZipFile(FIXTURE) as src, zipfile.ZipFile(out, "w") as dst:
        for name in src.namelist():
            data = src.read(name)
            if name == "word/document.xml":
                assert old in data
                data = data.replace(old, f"<w:u {attrs}/>".encode())
            dst.writestr(name, data)
    return out.getvalue()


def _saved(doc: Document) -> list[dict[str, str]]:
    with zipfile.ZipFile(io.BytesIO(write_docx(doc))) as z:
        root = ET.fromstring(z.read("word/document.xml"))
    return [{k.replace(W, ""): v for k, v in el.attrib.items()} for el in root.iter(f"{W}u")]


def test_colour_and_theme_colour_survive_saving() -> None:
    doc = read_docx(FIXTURE)
    assert doc.main.blocks[0].runs[0].r_pr.u_color == "#C49A00"
    assert _saved(doc) == [GOLD, GOLD]  # the paragraph mark and the run


def test_theme_colour_alone_is_resolved_and_not_written_out() -> None:
    doc = read_docx(_with_underline('w:val="wave" w:themeColor="accent1" w:themeShade="80"'))
    r_pr = doc.main.blocks[0].runs[0].r_pr
    base = QColor(f"#{doc.theme_colors['accent1'].lstrip('#')}")
    assert QColor(r_pr.u_color).red() == pytest.approx(base.red() * 0x80 / 255, abs=1)
    assert _saved(doc)[-1] == {"val": "wave", "themeColor": "accent1", "themeShade": "80"}


def test_chosen_colour_replaces_the_one_of_the_file() -> None:
    doc = read_docx(FIXTURE)
    doc.main.blocks[0].runs[0].r_pr.u_color = "#FF0000"
    assert _saved(doc)[-1] == {"val": "single", "color": "FF0000"}


@pytest.mark.parametrize(
    ("attrs", "color"),
    [
        ('w:val="single"', None),
        ('w:val="single" w:color="auto"', None),
        ('w:color="0000ff"', "#0000FF"),
    ],
)
def test_colour_of_the_drawn_line(attrs: str, color: str | None) -> None:
    doc = read_docx(_with_underline(attrs))
    portions = decompose_paragraph_to_portions(doc.main.blocks[0], doc)
    assert {po.underline_color for po in portions if po.text} == {color}


def test_the_colour_comes_and_goes_with_the_underline() -> None:
    style = RunProperties(u="single", u_color="#C49A00", u_color_src=("#C49A00", ()))
    assert merge_r_props(style, RunProperties(b=True)).u_color == "#C49A00"
    assert merge_r_props(style, RunProperties(u="double")).u_color is None


def test_an_insertion_is_underlined_in_the_colour_of_its_author() -> None:
    doc = Document()
    r_pr = RunProperties(u="single", u_color="#C49A00", ins=RevisionStamp(author="A"))
    para = Paragraph(runs=[TextItem("new", r_pr)])
    doc.main.blocks = [para]
    reindex(doc)
    (po,) = [p for p in decompose_paragraph_to_portions(para, doc) if p.text]
    assert po.underline == "single" and po.underline_color is None


def test_the_line_is_painted_gold_and_the_letters_black(qtbot: Any) -> None:
    view = WriterCanvasView(read_docx(FIXTURE))
    qtbot.addWidget(view)
    view.resize(900, 500)
    view.show()
    image = view.viewport().grab().toImage()
    found = {
        image.pixelColor(x, y).name() for x in range(image.width()) for y in range(image.height())
    }
    assert "#c49a00" in found
    assert "#000000" in found


def test_format_painter_takes_the_colour_along(qtbot: Any) -> None:
    doc = Document()
    red = RunProperties(u="single", u_color="#FF0000")
    source, target = Paragraph(runs=[TextItem("from", red)]), Paragraph(runs=[TextItem("to")])
    doc.main.blocks = [source, target]
    reindex(doc)
    view = WriterCanvasView(doc)
    qtbot.addWidget(view)
    view.format_painter_props = red
    view.controller.selection = Selection(DocPos(target.id, 0), DocPos(target.id, 2))
    view._apply_format_painter()
    assert _saved(view.doc)[-1] == {"val": "single", "color": "FF0000"}
