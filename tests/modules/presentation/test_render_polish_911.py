# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#915, #916: inherited title size, prompt frames, stand-in faces and shrunk pictures."""

from __future__ import annotations

import io
import zipfile

import pytest
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QFontInfo, QImage, QPainter, QPicture

from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.io.pptx_writer import write_pptx
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.shape import PlaceholderInfo, Shape
from atboffice.modules.presentation.models.text import Paragraph, TextBody, TextRun
from atboffice.modules.presentation.views import shape_item
from atboffice.modules.presentation.views.picture_painter import paint_picture, shrunk_for
from atboffice.modules.presentation.views.slide_canvas import SlideScene
from atboffice.modules.presentation.views.vertical_layout import render_vertical_text
from atboffice.utils import font_registry
from atboffice.utils.font_registry import slide_font_families


def _deck_with_partial_layout_style() -> bytes:
    """A deck whose title layout says only ``cap`` and whose master says the rest."""
    deck = Presentation()
    slide = deck.add_slide(layout="title")
    slide.shapes = [
        Shape(
            id="t",
            type="text",
            placeholder=PlaceholderInfo(type="ctrTitle"),
            text=TextBody.from_text("Brownbag"),
        )
    ]
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(write_pptx(deck))) as src, zipfile.ZipFile(out, "w") as dst:
        for name in src.namelist():
            data = src.read(name).decode("utf-8") if name.endswith(".xml") else src.read(name)
            if name == "ppt/slideMasters/slideMaster1.xml":
                start, end = data.index("<p:titleStyle>"), data.index("</p:titleStyle>")
                data = (
                    data[:start] + '<p:titleStyle><a:lvl1pPr algn="r"><a:defRPr sz="4400" i="1">'
                    '<a:solidFill><a:srgbClr val="123456"/></a:solidFill>'
                    '<a:latin typeface="Georgia"/></a:defRPr></a:lvl1pPr>' + data[end:]
                )
            elif name == "ppt/slideLayouts/slideLayout1.xml":
                head, rest = data.split('<p:ph type="title"', 1)
                style = '<a:lstStyle><a:lvl1pPr><a:defRPr cap="all"/></a:lvl1pPr></a:lstStyle>'
                assert "<a:lstStyle/>" in rest
                data = head + '<p:ph type="ctrTitle"' + rest.replace("<a:lstStyle/>", style, 1)
            elif name == "ppt/slides/slide1.xml":
                data = _bare_runs(data)
            dst.writestr(name, data)
    return out.getvalue()


def _bare_runs(xml: str) -> str:
    """The slide's own run and paragraph properties taken out, so that all is inherited."""
    from atboffice.vfs import etree as ET

    root = ET.fromstring(xml)
    for el in list(root.iter()):
        if el.tag.endswith(("}rPr", "}pPr")):
            el.getparent().remove(el)
    return ET.tostring(root, encoding="unicode")


def test_partial_layout_style_keeps_the_masters_other_attributes() -> None:
    title = read_pptx(_deck_with_partial_layout_style()).slides[0].shapes[0]
    para = title.text.paragraphs[0]
    run = para.runs[0]
    assert (run.size, run.cap, run.italic, run.font) == (44.0, "all", True, "Georgia")
    assert run.color.upper() == "#123456"
    assert para.props["algn"] == "r"


def test_tw_cen_mt_is_shown_in_arial_where_it_is_missing(qapp) -> None:
    if any(f.startswith("Tw Cen MT") for f in QFontDatabase.families()):
        pytest.skip("Tw Cen MT is installed")
    font, arial = QFont(), QFont()
    font.setFamilies(slide_font_families("Tw Cen MT"))
    arial.setFamilies(slide_font_families("Arial"))
    assert QFontInfo(font).family() == QFontInfo(arial).family()


@pytest.mark.parametrize(
    ("family", "stand_in", "others"),
    [
        ("Tw Cen MT", "Arial", ["Calibri", "Arial", "Segoe UI"]),
        ("Tw Cen MT Condensed", "Arial", ["Calibri", "Segoe UI"]),
        ("Poppins", "Courier New", ["Calibri", "Arial", "Courier New"]),
    ],
)
def test_stand_in_comes_before_one_already_listed(
    qapp, monkeypatch, family: str, stand_in: str, others: list[str]
) -> None:
    """#952: on Windows the plain list has Calibri first and Arial further down."""
    lists = {family: [family, *others], stand_in: [stand_in, "Segoe UI", "Tahoma"]}
    monkeypatch.setattr(font_registry, "text_font_families", lambda name: list(lists[name]))
    fams = slide_font_families(family)
    assert fams[:2] == [family, stand_in]
    assert fams.index(stand_in) < fams.index("Calibri")
    assert len(fams) == len(set(fams))
    assert set(fams) >= {family, *others}


def test_other_faces_keep_their_stand_ins(qapp) -> None:
    for family in ("Calibri", "Arial", "Georgia"):
        assert slide_font_families(family) == font_registry.text_font_families(family)


@pytest.mark.parametrize("prompt", ["00 MONTH 2022", ""])
def test_only_a_layouts_own_prompt_has_a_solid_frame(qapp, monkeypatch, prompt: str) -> None:
    frame = QColor("#FF0000")
    monkeypatch.setattr(shape_item, "PLACEHOLDER_OUTLINE_COLOR", frame)
    deck = Presentation()
    slide = deck.add_slide(layout="blank")
    body = TextBody(paragraphs=[Paragraph()], prompt_run=TextRun(text=prompt, size=10.0))
    slide.shapes = [
        Shape(
            id="d",
            type="text",
            x=20,
            y=20,
            w=200,
            h=13,
            text=body,
            placeholder=PlaceholderInfo(type="body", idx=14),
        )
    ]
    scene = SlideScene(slide=slide, presentation=deck)
    scene.show_placeholder_prompts = True
    image = QImage(480, 106, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.white)
    painter = QPainter(image)
    scene.render(painter, QRectF(image.rect()), QRectF(0, 0, 240, 53))
    painter.end()

    def is_frame(x: int, y: int) -> bool:
        return image.pixelColor(x, y).red() > 200 and image.pixelColor(x, y).green() < 160

    along_top = [any(is_frame(x, y) for y in range(38, 44)) for x in range(44, 436)]
    assert any(along_top)
    assert all(along_top) == bool(prompt)


def _striped() -> QImage:
    """One dark column in every eight: a quarter-size copy is evenly light grey."""
    image = QImage(1600, 160, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.white)
    painter = QPainter(image)
    for x in range(0, 1600, 8):
        painter.fillRect(x, 0, 1, 160, Qt.GlobalColor.black)
    painter.end()
    return image


def test_a_much_shrunk_picture_keeps_its_thin_strokes(qapp) -> None:
    out = QImage(100, 10, QImage.Format.Format_RGB32)
    painter = QPainter(out)
    paint_picture(painter, _striped(), Shape(id="p", type="image"), 100.0, 10.0)
    painter.end()
    greys = {out.pixelColor(x, 5).lightness() for x in range(2, 98)}
    assert 200 <= min(greys) and max(greys) <= 240, greys


def test_pictures_are_not_shrunk_when_enlarged_or_recorded(qapp) -> None:
    source = _striped()
    out = QImage(1600, 160, QImage.Format.Format_RGB32)
    painter = QPainter(out)
    painter.scale(8.0, 8.0)
    assert shrunk_for(painter, source, QRectF(0, 0, 200, 20)) is source
    painter.end()
    record = QPicture()  # drawn later at a size nobody knows yet
    painter = QPainter(record)
    assert shrunk_for(painter, source, QRectF(0, 0, 100, 10)) is source
    painter.end()


def test_a_tight_vertical_poem_is_not_clipped_or_overlapped(qapp) -> None:
    """Two columns in a box narrower than they are, as tall as one line exactly."""
    size, chars = 20.0, 6
    body = TextBody(
        vert="eaVert",
        paragraphs=[Paragraph(runs=[TextRun(text="国" * chars, size=size)]) for _ in range(2)],
    )
    image = QImage(400, 640, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.white)
    painter = QPainter(image)
    painter.scale(4.0, 4.0)
    box = QRectF(40.0, 20.0, 30.0, size * chars)
    render_vertical_text(painter, body, box, lambda _c: QColor("black"))
    painter.end()

    def runs(inked: list[bool]) -> int:
        return sum(now and not before for before, now in zip([False, *inked], inked))

    def dark(x: int, y: int) -> bool:
        return image.pixelColor(x, y).lightness() < 128

    columns = [any(dark(x, y) for y in range(640)) for x in range(400)]
    assert runs(columns) == 2, "the columns touch"
    first = columns.index(True)
    rows = [any(dark(x, y) for x in range(first, first + 80)) for y in range(640)]
    assert runs(rows) == chars, "characters touch or are missing"
