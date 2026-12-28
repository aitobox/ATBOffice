# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1170: the attributes of ``a:outerShdw`` are saved as they were."""

from __future__ import annotations

import io

import pytest

from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.io.xml_utils import shadow_to_xml
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.shape import Shadow, Shape
from atboffice.vfs import etree as ET
from tests.presentation.pptx_r9_helpers import (
    NS,
    SLIDE,
    add_textbox,
    edited,
    fixture,
    part,
    save,
    with_parts,
)

DECK = "Text_withShadow_100chars"
BOX = "bulletColor"


def _shadows(root) -> list[dict[str, str]]:
    return [dict(el.attrib) for el in root.findall(".//a:outerShdw", NS)]


def _shape_deck(attrs: str) -> Presentation:
    """A deck whose text box has an ``a:outerShdw`` with ``attrs``."""
    effect = (
        f"<a:noFill/><a:effectLst><a:outerShdw {attrs}>"
        '<a:srgbClr val="112233"/></a:outerShdw></a:effectLst></p:spPr>'
    ).encode()
    data = with_parts(
        fixture(BOX), {SLIDE: lambda xml: xml.replace(b"<a:noFill/></p:spPr>", effect)}
    )
    return read_pptx(io.BytesIO(data))


def _saved(pres: Presentation) -> dict[str, str]:
    add_textbox(pres)
    (found,) = _shadows(part(save(pres)))
    return found


def test_text_shadows_are_saved_as_they_were() -> None:
    before, after, _data = edited(DECK)
    assert _shadows(after) == _shadows(before)
    first, skewed = _shadows(after)[0], _shadows(after)[2]
    assert first["algn"] == "bl"
    assert skewed["kx"] == "1200000"
    assert "dist" not in skewed and "sx" not in skewed and "algn" not in skewed


@pytest.mark.parametrize(
    "attrs",
    [
        {},
        {"blurRad": "40005", "dist": "22987", "dir": "5400001", "rotWithShape": "0"},
        {"dist": "100", "algn": "ctr", "rotWithShape": "1"},
        {"sx": "102000", "sy": "-23000", "kx": "-1200000", "ky": "60000", "algn": "br"},
    ],
)
def test_the_shadow_of_a_shape_is_saved_as_it_was(attrs: dict[str, str]) -> None:
    written = " ".join(f'{k}="{v}"' for k, v in attrs.items())
    assert _saved(_shape_deck(written)) == attrs


def test_only_what_was_changed_is_written_anew() -> None:
    pres = _shape_deck('blurRad="63500" dir="13500000" sy="23000" kx="1200000" algn="bl"')
    shadow = pres.slides[0].shapes[0].shadow
    shadow.dist = 4.0
    shadow.angle = 90.0
    assert _saved(pres) == {
        "blurRad": "63500",
        "dist": "50800",
        "dir": "5400000",
        "sy": "23000",
        "kx": "1200000",
        "algn": "bl",
    }


def test_a_percentage_is_written_as_a_number() -> None:
    assert _saved(_shape_deck('dist="38100" sy="50%"'))["sy"].lstrip("-").isdigit()


def test_a_copy_keeps_the_attributes() -> None:
    pres = _shape_deck('blurRad="63500" kx="1200000" algn="bl"')
    shapes = pres.slides[0].shapes
    shapes[0] = Shape.from_dict(shapes[0].to_dict())
    assert _saved(pres) == {"blurRad": "63500", "kx": "1200000", "algn": "bl"}


def test_a_new_shadow_is_written_as_before() -> None:
    root = ET.fromstring(f'<x xmlns:a="{NS["a"]}">{shadow_to_xml(Shadow())}</x>')
    assert _shadows(root) == [
        {
            "blurRad": "38100",
            "dist": "12700",
            "dir": "5400000",
            "algn": "tl",
            "rotWithShape": "0",
        }
    ]


def test_bad_attributes_from_a_copy_are_not_written() -> None:
    data = {**Shadow().to_dict(), "src": {"attrs": {"kx": '1" x="', "z": "1"}, "read": {}}}
    root = ET.fromstring(f'<x xmlns:a="{NS["a"]}">{shadow_to_xml(Shadow.from_dict(data))}</x>')
    assert set(_shadows(root)[0]) <= {"blurRad", "dist", "dir", "sx", "sy", "algn"}
