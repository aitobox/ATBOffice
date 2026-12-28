# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1167: text turned against its shape (``a:bodyPr rot``) and text in a right triangle."""

from __future__ import annotations

import io

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QImage

from atboffice.drawing.preset_geometries.text_rect import preset_text_rect
from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.text import TextBody
from atboffice.modules.presentation.views.shape_item import ShapeGraphicsItem
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from atboffice.modules.presentation.views.text_editor import ShapeTextEditorItem
from tests.presentation.pptx_r9_helpers import (
    NS,
    SLIDE,
    add_textbox,
    edited,
    fixture,
    load,
    part,
    save,
    with_parts,
)

DECK = "tdf149551_vert270AndTextRot"
WIDTH = 960


def _render(pres: Presentation) -> QImage:
    return render_slide_high_fidelity(pres.slides[0], pres, WIDTH, round(WIDTH * pres.h / pres.w))


def _ink(pres: Presentation) -> list[tuple[float, float]]:
    """Where the slide has black text, in points."""
    image, k = _render(pres), WIDTH / pres.w
    return [
        (x / k, y / k)
        for y in range(image.height())
        for x in range(image.width())
        if max(image.pixelColor(x, y).getRgb()[:3]) < 110
    ]


def _deck(change) -> Presentation:
    return read_pptx(io.BytesIO(with_parts(fixture(DECK), {SLIDE: change})))


def _body_pr(data: bytes):
    return part(data).find(".//p:sp/p:txBody/a:bodyPr", NS)


def test_the_rotation_is_read_and_saved() -> None:
    assert load(DECK).slides[0].shapes[0].text.body_rot == pytest.approx(12.0)
    _before, after, _data = edited(DECK)
    body = after.find(".//p:sp/p:txBody/a:bodyPr", NS)
    assert (body.get("rot"), body.get("vert")) == ("720000", "vert270")


@pytest.mark.parametrize("value", ["0", "-5400000", "10800000", "1"])
def test_every_rotation_is_saved_as_it_was(value: str) -> None:
    new = f'rot="{value}"'.encode()
    pres = _deck(lambda xml: xml.replace(b'rot="720000"', new))
    add_textbox(pres)
    assert _body_pr(save(pres)).get("rot") == value


def test_text_without_a_rotation_gets_none() -> None:
    pres = _deck(lambda xml: xml.replace(b' rot="720000"', b""))
    assert pres.slides[0].shapes[0].text.body_rot is None
    assert "bodyRot" not in pres.slides[0].shapes[0].text.to_dict()
    add_textbox(pres)
    assert _body_pr(save(pres)).get("rot") is None


def test_the_rotation_survives_a_copy_and_the_editor(qapp) -> None:
    shape = load(DECK).slides[0].shapes[0]
    assert TextBody.from_dict(shape.text.to_dict()).body_rot == shape.text.body_rot
    editor = ShapeTextEditorItem(ShapeGraphicsItem(shape))
    assert editor.to_text_body().body_rot == shape.text.body_rot


def test_a_right_triangle_holds_its_text_where_it_is_wide() -> None:
    assert preset_text_rect("rtTriangle", 120, 60) == QRectF(10, 35, 60, 20)
    assert preset_text_rect("rtTriangle", 120, 60, True, True) == QRectF(50, 5, 60, 20)


def test_the_text_stands_inside_the_triangle(qapp) -> None:
    pres = load(DECK)
    shape = pres.slides[0].shapes[0]
    ink = _ink(pres)
    assert len(ink) > 200
    for x, y in ink:
        across, down = (x - shape.x) / shape.w, (y - shape.y) / shape.h
        assert 0.0 < across < 1.0 and across < down + 0.02 < 1.0


def _slope(ink: list[tuple[float, float]]) -> float:
    """How much lower the right third of the text stands than the left third."""
    ink = sorted(ink)
    third = len(ink) // 3
    left, right = ink[:third], ink[-third:]
    mean = [tuple(sum(v) / len(v) for v in zip(*side, strict=True)) for side in (left, right)]
    return (mean[1][1] - mean[0][1]) / (mean[1][0] - mean[0][0])


def test_the_text_is_tilted(qapp) -> None:
    level = _deck(lambda xml: xml.replace(b' rot="720000"', b""))
    assert _slope(_ink(level)) == pytest.approx(0.0, abs=0.05)
    assert _slope(_ink(load(DECK))) == pytest.approx(0.2126, abs=0.05)  # tan 12°


@pytest.mark.parametrize(
    ("rot", "flipped", "turn"),
    [(None, False, 0), (None, True, 0), (0, True, 0), (180, True, 0), (180, False, 180)],
)
def test_a_flip_and_a_half_turn_cancel_out(rot, flipped: bool, turn: float) -> None:
    assert TextBody(body_rot=rot).turn_in_shape(flipped) == turn


def test_flipped_text_with_a_half_turn_is_painted_as_before(qapp) -> None:
    def flip(rot: bytes):
        return lambda xml: xml.replace(b' rot="720000"', rot).replace(
            b'<a:xfrm><a:off x="734970"', b'<a:xfrm flipV="1"><a:off x="734970"'
        )

    assert _render(_deck(flip(b' rot="10800000"'))) == _render(_deck(flip(b"")))
