# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1120: the threshold of a black and white picture is read, painted and saved."""

from __future__ import annotations

import io
import zipfile

import pytest
from PySide6.QtGui import QColor, QImage

from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.views.picture_painter import apply_picture_adjustments
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from tests.presentation.pptx_r9_helpers import (
    NS,
    SLIDE,
    add_textbox,
    edited,
    fixture,
    load,
    part,
    save,
)

DECK = "tdf89928-blackWhiteEffectThreshold"


def _deck_with(mark: str) -> io.BytesIO:
    out = io.BytesIO()
    with zipfile.ZipFile(fixture(DECK)) as src, zipfile.ZipFile(out, "w") as dst:
        for name in src.namelist():
            data = src.read(name)
            if name == SLIDE:
                data = data.replace(b'<a:biLevel thresh="75000"/>', mark.encode())
            dst.writestr(name, data)
    out.seek(0)
    return out


def test_the_threshold_is_saved_as_it_was() -> None:
    before, after, _data = edited(DECK)
    for xml in (before, after):
        assert [e.get("thresh") for e in xml.iterfind(".//a:biLevel", NS)] == ["75000", "75000"]


@pytest.mark.parametrize(
    ("mark", "value", "saved"),
    [
        ('<a:biLevel thresh="25000"/>', 0.25, "25000"),
        ('<a:biLevel thresh="0"/>', 0.0, "0"),
        ('<a:biLevel thresh="100000"/>', 1.0, "100000"),
        ('<a:biLevel thresh="900000"/>', 1.0, "100000"),
        ('<a:biLevel thresh="odd"/>', 0.5, "50000"),
        ("<a:biLevel/>", 0.5, "50000"),
    ],
)
def test_other_thresholds(mark, value, saved) -> None:
    pres = read_pptx(_deck_with(mark))
    shape = pres.slides[0].shapes[0]
    assert (shape.color_mode, shape.bilevel_thresh) == ("bw", value)
    assert Shape.from_dict(shape.to_dict()).bilevel_thresh == value
    add_textbox(pres)  # or the slide is saved as it was
    assert part(save(pres)).find(".//a:biLevel", NS).get("thresh") == saved


def test_the_left_square_is_black_and_the_right_one_white(qapp) -> None:
    pres = load(DECK)
    image = render_slide_high_fidelity(pres.slides[0], pres, 1280, round(1280 * pres.h / pres.w))
    k = 1280 / pres.w
    seen = [
        image.pixelColor(int((s.x + s.w / 2) * k), int((s.y + s.h / 2) * k)).name()
        for s in pres.slides[0].shapes[:2]
    ]
    assert seen == ["#000000", "#ffffff"]


def test_one_picture_with_two_thresholds(qapp) -> None:
    picture = QImage(2, 2, QImage.Format.Format_ARGB32)
    picture.fill(QColor(150, 150, 150))

    def shown(**look) -> str:
        shape = Shape(id="p", type="image", color_mode="bw", **look)
        return apply_picture_adjustments(picture, shape).pixelColor(0, 0).name()

    assert (shown(), shown(bilevel_thresh=0.75), shown()) == ("#ffffff", "#000000", "#ffffff")
