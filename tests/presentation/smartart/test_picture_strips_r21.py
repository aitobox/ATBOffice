# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1362: Picture Strips without a usable drawing are outlined boxes with their pictures."""

from __future__ import annotations

import io
import json

import pytest

from atboffice.drawing.diagram_layouts import picture_strip_parts
from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.models.shape import Fill, Shape
from atboffice.modules.presentation.smartart.engine import SmartArtEngine, relayout
from atboffice.modules.presentation.smartart.pictures import kept_picture, picture_fill
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from tests.presentation.pptx_r9_helpers import add_textbox, fixture, load, names, part, save

DECK = "smartart-picture-strip"
BOX = {"x": 10.0, "y": 20.0, "w": 600.0, "h": 400.0}
SCALE = 1108 / 720  # of PowerPoint's picture, in pixels for each point


def _diagram(pres=None) -> Shape:
    (shape,) = [s for s in (pres or load(DECK)).slides[0].shapes if s.sa]
    return shape


def test_the_strips_stand_where_powerpoint_has_them() -> None:
    diagram = _diagram()
    assert diagram.sa["layout"] == "PictureStrips"
    boxes, pictures = diagram.kids[::2], diagram.kids[1::2]
    assert [box.text.plain_text for box in boxes] == ["A", "B", "C"]
    for index, (box, picture) in enumerate(zip(boxes, pictures, strict=True)):
        down = index * 205.3
        assert (box.x * SCALE, box.y * SCALE) == (
            pytest.approx(413, abs=3),
            pytest.approx(155 + down, abs=3),
        )
        assert (box.w * SCALE, box.h * SCALE) == (
            pytest.approx(522, abs=3),
            pytest.approx(163, abs=3),
        )
        assert picture.x * SCALE == pytest.approx(393, abs=3)
        assert picture.y * SCALE == pytest.approx(133 + down, abs=3)


def test_each_strip_shows_its_own_picture(qapp) -> None:
    pictures = [kid.fill for kid in _diagram().kids[1::2]]
    assert [fill.type for fill in pictures] == ["img"] * 3
    assert [fill.image_path for fill in pictures] == [f"ppt/media/image{i}.png" for i in (1, 2, 3)]
    assert all(fill.image_bytes and fill.fill_to_rect for fill in pictures)


def test_the_slide_looks_as_in_powerpoint(qapp) -> None:
    pres = load(DECK)
    image = render_slide_high_fidelity(pres.slides[0], pres, 1108, 831)
    edge = image.pixelColor(800, round(_diagram(pres).kids[0].y * SCALE))
    assert edge.blue() > edge.red() + 20  # a line in the accent colour
    assert image.pixelColor(700, 237).lightness() > 250  # on white paper
    letter = [image.pixelColor(x, 237).lightness() for x in range(520, 580)]
    assert min(letter) < 60
    assert image.pixelColor(450, 297).lightness() < 60  # the rule at the foot of the picture


def test_strips_take_the_columns_that_make_them_largest() -> None:
    def columns(count: int, width: float, height: float) -> int:
        nodes = [p for p in picture_strip_parts(count, width, height) if p.kind == "node"]
        return len({round(p.x) for p in nodes if p.y == nodes[0].y})

    assert columns(3, 480, 320) == 1
    assert columns(4, 600, 300) == 2
    assert picture_strip_parts(0, 100, 100) == []
    for count in (1, 2, 5, 9):
        for p in picture_strip_parts(count, 600, 400):
            assert p.x >= -1e-6 and p.x + p.w <= 600 + 1e-6
            assert p.y >= -1e-6 and p.y + p.h <= 400 + 1e-6


def test_sub_items_are_bullets_in_the_strip() -> None:
    items = [{"id": "a", "text": "A", "kids": [{"id": "b", "text": "B"}]}]
    strip, _picture = SmartArtEngine().layout("PictureStrips", items, BOX)["shapes"]
    assert [(line["t"], line["lvl"]) for line in strip["text"]["lines"]] == [("A", 0), ("B", 1)]
    assert strip["text"]["anchor"] == "t"


def test_an_item_without_a_picture_has_an_empty_place() -> None:
    shape = Shape(id="d", type="group", x=0, y=0, w=300, h=200)
    shape.sa = {"layout": "PictureStrips", "items": [{"id": "a", "text": "A"}]}
    relayout(shape)
    assert shape.kids[1].fill.type == "solid"


def test_a_kept_picture_is_plain_data() -> None:
    fill = Fill.image_fill("ppt/media/image1.png", image_bytes=b"\x89PNG")
    fill.fill_to_rect = (-0.25, 0.0, -0.25, 0.0)
    kept = json.loads(json.dumps(kept_picture(fill)))
    assert picture_fill(kept) == fill
    assert picture_fill(kept).image_bytes == b"\x89PNG"
    assert picture_fill({"fill": kept["fill"], "data": "?"}).image_bytes is None


def test_an_untouched_diagram_is_saved_as_it_was() -> None:
    pres = load(DECK)
    add_textbox(pres)
    data = save(pres)
    assert names(fixture(DECK)) <= names(data)
    name = "ppt/diagrams/data1.xml"
    assert len(list(part(data, name).iter("{*}blip"))) == 3


def test_an_edited_diagram_keeps_its_pictures() -> None:
    pres = load(DECK)
    diagram = _diagram(pres)
    before = [kid.fill.image_bytes for kid in diagram.kids[1::2]]
    diagram.sa["items"][0]["text"] = "New"
    relayout(diagram)
    again = _diagram(read_pptx(io.BytesIO(save(pres))))
    assert again.sa["layout"] == "PictureStrips"
    assert [kid.text.plain_text for kid in again.kids[::2]] == ["New", "B", "C"]
    assert [kid.fill.image_bytes for kid in again.kids[1::2]] == before
    assert all(kid.fill.fill_to_rect == (-0.25, 0.0, -0.25, 0.0) for kid in again.kids[1::2])
