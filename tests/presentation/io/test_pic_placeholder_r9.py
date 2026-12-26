# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1040: a picture in a placeholder takes its place and shape from the layout."""

from __future__ import annotations

import copy

import pytest
from PySide6.QtGui import QColor

from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.models.shape import PlaceholderInfo
from tests.presentation.pptx_r9_helpers import NS, add_textbox, edited, load, part, save

DECK = "customshape-bitmapfill-srcrect"


def _box(shape) -> tuple[float, float, float, float]:
    return (shape.x, shape.y, shape.w, shape.h)


def test_place_and_geometry_come_from_the_layout() -> None:
    pic = load(DECK).slides[0].shapes[0]
    assert pic.type == "image"
    assert (pic.placeholder.type, pic.placeholder.idx) == ("obj", 1)
    assert _box(pic) == pytest.approx((487.56, 104.88, 432.57, 315.97), abs=0.02)
    assert (pic.geom, pic.adj) == ("roundRect", {"adj": 10813.0})


def test_saving_keeps_the_placeholder_and_the_layout_geometry() -> None:
    _before, after, data = edited(DECK)
    pic = after.find(".//p:pic", NS)
    assert dict(pic.find("p:nvPicPr/p:nvPr/p:ph", NS).attrib) == {"idx": "1"}
    assert pic.find("p:nvPicPr/p:cNvPicPr/a:picLocks", NS).get("noGrp") == "1"
    assert pic.find("p:spPr/a:prstGeom", NS).get("prst") == "roundRect"
    assert pic.find("p:spPr/a:ln", NS) is None  # still the layout's
    assert _box(read_pptx(data).slides[0].shapes[0]) == _box(load(DECK).slides[0].shapes[0])


def test_the_placeholder_size_is_kept() -> None:
    pres = load(DECK)
    pres.slides[0].shapes[0].placeholder = PlaceholderInfo(type="pic", idx=13, sz="half")
    ph = part(save(pres)).find(".//p:pic/p:nvPicPr/p:nvPr/p:ph", NS)
    assert dict(ph.attrib) == {"type": "pic", "sz": "half", "idx": "13"}
    info = pres.slides[0].shapes[0].placeholder
    assert PlaceholderInfo.from_dict(info.to_dict()) == info


def test_the_slide_shows_the_large_rounded_picture(qapp) -> None:
    from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity

    pres = load(DECK)
    image = render_slide_high_fidelity(pres.slides[0], pres, 960, 540)
    red, white = QColor("#FF0000"), QColor("#FFFFFF")
    assert image.pixelColor(700, 260) == red
    assert image.pixelColor(490, 107) == white  # the rounded corner
    assert image.pixelColor(20, 20) == white


@pytest.mark.parametrize("change", ["layout", "design", "size"])
def test_layout_changes_do_not_stretch_the_picture(change: str) -> None:
    pres = load(DECK)
    pic = pres.slides[0].shapes[0]
    ratio = pic.w / pic.h
    if change == "layout":
        pres.apply_layout(pres.slides[0], "content")
    elif change == "design":
        pres.apply_design("default")
    else:
        pres.change_size(pres.w / 2, pres.h / 2)
    now = next(s for s in pres.slides[0].shapes if s.type == "image")
    assert now.w / now.h == pytest.approx(ratio, rel=0.01)


def test_the_outline_does_not_take_the_picture_for_the_body(qapp) -> None:
    from atboffice.modules.presentation.views.workspace import OutlineEditorWidget

    slide = copy.deepcopy(load(DECK).slides[0])
    assert OutlineEditorWidget._body_shape(slide) is None


def test_an_edited_picture_keeps_its_own_place() -> None:
    pres = load(DECK)
    pres.slides[0].shapes[0].x = 100.0
    add_textbox(pres)
    assert read_pptx(save(pres)).slides[0].shapes[0].x == pytest.approx(100.0, abs=0.02)
