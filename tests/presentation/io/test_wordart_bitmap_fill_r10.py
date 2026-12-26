# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1075: picture-filled WordArt keeps its picture and fills its shape."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QRectF

from atboffice.modules.common.wordart_textpath import fitted_text_path, textpath_font
from atboffice.modules.presentation.io.text_picture_fill import picture_layout, text_picture
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.text import TextRun
from atboffice.modules.presentation.views.shape_clipboard import shapes_from_mime, shapes_to_mime
from atboffice.modules.presentation.views.slide_canvas import SlideScene
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from atboffice.modules.presentation.views.text_editor import ShapeTextEditorItem
from atboffice.vfs import etree as ET
from tests.presentation.lectern_command_helpers import Lectern
from tests.presentation.pptx_r9_helpers import NS, SLIDE, edited, load, names, part, save

DECK = "tdf139618_WordArtBitmapFill"
FILLS = ".//a:r/a:rPr/a:blipFill"
RELS = "ppt/slides/_rels/slide1.xml.rels"


def _ink(pres: Presentation) -> QRectF:
    """The box the picture's many colours take up on the slide, in points."""
    image = render_slide_high_fidelity(pres.slides[0], pres, 680, round(680 * pres.h / pres.w))
    hits = [
        (x, y)
        for x in range(0, image.width(), 2)
        for y in range(0, image.height(), 2)
        if image.pixelColor(x, y).saturation() > 90
    ]
    assert hits
    k = pres.w / image.width()
    xs, ys = [x for x, _ in hits], [y for _, y in hits]
    return QRectF(min(xs) * k, min(ys) * k, (max(xs) - min(xs)) * k, (max(ys) - min(ys)) * k)


def test_the_text_picture_survives_an_edit_of_the_slide() -> None:
    before, after, data = edited(DECK)
    assert len(before.findall(FILLS, NS)) == len(after.findall(FILLS, NS)) == 2
    targets = {r.get("Id"): r.get("Target") for r in part(data, RELS)}
    for fill in after.findall(FILLS, NS):
        assert fill.get("rotWithShape") == "1"
        assert fill.find("a:srcRect", NS) is not None
        assert dict(fill.find("a:tile", NS).attrib) == {
            "tx": "0",
            "ty": "0",
            "sx": "100000",
            "sy": "100000",
            "flip": "none",
            "algn": "tl",
        }
        rid = fill.find("a:blip", NS).get(f"{{{NS['r']}}}embed")
        assert targets[rid] == "../media/image1.jpg"
    assert after.find(".//a:rPr/a:gradFill", NS) is None
    assert [n for n in names(data) if "/media/" in n] == ["ppt/media/image1.jpg"]


def test_the_warped_text_fills_its_shape_with_the_picture(qapp) -> None:
    pres = load(DECK)
    shape = pres.slides[0].shapes[0]
    ink = _ink(pres)
    assert ink.left() == pytest.approx(shape.x, abs=8)
    assert ink.top() == pytest.approx(shape.y, abs=8)
    assert ink.width() == pytest.approx(shape.w, abs=12)
    assert ink.height() == pytest.approx(shape.h, abs=12)


def test_plain_text_shows_the_picture_too(qapp) -> None:
    pres = load(DECK)
    text = pres.slides[0].shapes[0].text
    text.warp = None
    for para in text.paragraphs:
        for run in para.runs:
            run.size = 96
    image = render_slide_high_fidelity(pres.slides[0], pres, 680, 453)
    hues = {
        image.pixelColor(x, y).hue() // 40
        for x in range(0, 680, 2)
        for y in range(0, 453, 2)
        if image.pixelColor(x, y).saturation() > 120
    }
    assert len(hues) >= 5  # the gradient that stood in for it was one muddy tone


def test_editing_the_text_keeps_the_picture_and_a_colour_replaces_it(qapp) -> None:
    pres = load(DECK)
    scene = SlideScene(
        slide=pres.slides[0], slide_width=pres.w, slide_height=pres.h, presentation=pres
    )
    item = scene._items_by_id[pres.slides[0].shapes[0].id]
    editor = ShapeTextEditorItem(item)
    body = editor.to_text_body()
    assert body.paragraphs[0].runs[0].grad["pic"]["media"] == "ppt/media/image1.jpg"
    cursor = editor.textCursor()
    cursor.select(cursor.SelectionType.Document)
    editor.setTextCursor(cursor)
    editor.set_font_color("#112233")
    assert all(r.grad is None for p in editor.to_text_body().paragraphs for r in p.runs)
    scene.clear()


def test_a_copy_in_another_deck_brings_the_picture(qapp) -> None:
    source, target = load(DECK), load("page_transparent_bitmap")
    target.props.setdefault("_media_map", {})["ppt/media/image1.jpg"] = b"another picture"
    shapes = source.slides[0].shapes
    mime = shapes_to_mime(shapes, source, source.slides[0])
    pasted = shapes_from_mime(mime, target).shapes
    target.slides[0].shapes.extend(pasted)
    pic = pasted[0].text.paragraphs[0].runs[0].grad["pic"]
    original = source.props["_media_map"]["ppt/media/image1.jpg"]
    assert target.props["_media_map"][pic["media"]] == original
    assert len(part(save(target), SLIDE).findall(FILLS, NS)) == 2


def test_a_run_dict_keeps_the_picture() -> None:
    run = load(DECK).slides[0].shapes[0].text.paragraphs[0].runs[0]
    assert TextRun.from_dict(run.to_dict()).grad == run.grad


def test_the_kept_markup_names_no_other_part() -> None:
    fill = ET.fromstring(
        f'<a:blipFill xmlns:a="{NS["a"]}" xmlns:r="{NS["r"]}"><a:blip r:embed="rId2" r:link="rId3">'
        '<a:alphaModFix amt="40000"/><a:extLst><a:ext uri="{svg}"><svgBlip r:embed="rId9"/></a:ext>'
        '</a:extLst></a:blip><a:srcRect l="10000" b="-5000"/><a:stretch/></a:blipFill>'
    )
    pic = text_picture(fill, "ppt/media/x.png")
    assert "rId" not in pic["xml"] and "extLst" not in pic["xml"]
    layout = picture_layout(pic["xml"])
    assert (layout.alpha, layout.crop, layout.tile) == (0.4, (0.1, 0.0, 0.0, 0.0), None)
    assert fill.find("a:blip", NS).get(f"{{{NS['r']}}}embed") == "rId2"  # the source is untouched


@pytest.mark.parametrize("preset", ["textPlain", "textDeflateInflate", "textWave1", "textFadeUp"])
def test_box_presets_stretch_text_over_the_box(qapp, preset) -> None:
    rect = QRectF(20, 30, 400, 200)
    path = fitted_text_path(
        "HH\nHHHH", textpath_font("Arial"), rect, preset, trim=True, align="ctr"
    )
    box = path.boundingRect()
    assert box.left() == pytest.approx(rect.left(), abs=1)
    assert box.right() == pytest.approx(rect.right(), abs=1)
    assert rect.adjusted(-1, -1, 1, 1).contains(box)


def test_a_short_line_keeps_its_proportion_and_side(qapp) -> None:
    rect, font = QRectF(0, 0, 400, 200), textpath_font("Arial")

    def first_line(align: str) -> QRectF:
        path = fitted_text_path("HH\nHHHH", font, rect, trim=True, align=align)
        upper = [p.boundingRect() for p in path.toSubpathPolygons()]
        upper = [b for b in upper if b.bottom() < 101]
        return QRectF(min(b.left() for b in upper), 0, max(b.right() for b in upper), 1)

    assert first_line("l").left() == pytest.approx(0, abs=0.5)
    assert first_line("r").width() == pytest.approx(400, abs=0.5)  # its right edge
    centred = first_line("ctr")
    assert centred.left() == pytest.approx(400 - centred.width(), abs=0.5)
    assert 80 < centred.left() < 130


def test_an_agents_colour_replaces_the_picture() -> None:
    deck = Lectern(load(DECK))
    shape = deck.pres.slides[0].shapes[0]
    colour = {"color": "#112233"}
    deck.ok("lectern.text.format_run", slide=0, shape_id=shape.id, format=colour)
    runs = [r for p in deck.pres.slides[0].shapes[0].text.paragraphs for r in p.runs]
    assert runs and all((r.color, r.grad) == ("#112233", None) for r in runs)
    deck.undo()
    runs = [r for p in deck.pres.slides[0].shapes[0].text.paragraphs for r in p.runs]
    assert all("pic" in r.grad for r in runs)
