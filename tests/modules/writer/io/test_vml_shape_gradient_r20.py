# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Gradient fills of VML shapes and text boxes (#1321)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PySide6.QtGui import QColor

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.models.document import Document
from tests.modules.writer._word_r18 import docx, page_image, paragraph, saved_part, shapes


def _doc(tmp_path: Path, fill: str, attrs: str = 'fillcolor="#d99594 [1941]"') -> Document:
    shape = (
        '<w:p><w:r><w:pict><v:shape id="box" style="position:absolute;margin-left:0;margin-top:0;'
        f'width:200pt;height:100pt;z-index:1" stroked="f" {attrs}>{fill}<v:textbox><w:txbxContent>'
        f"{paragraph('foo')}</w:txbxContent></v:textbox></v:shape></w:pict></w:r></w:p>"
    )
    return read_docx(docx(tmp_path / "gradient.docx", shape))


def _fill(tmp_path: Path, fill: str, **kwargs: str) -> Any:
    return shapes(_doc(tmp_path, fill, **kwargs))[0].fill


def test_a_text_box_has_the_second_colour_in_its_middle(qapp: Any, tmp_path: Path) -> None:
    doc = _doc(tmp_path, '<v:fill color2="#c0504d [3205]" focus="50%" type="gradient"/>')
    fill = shapes(doc)[0].fill
    assert fill.stops == [(0.0, "#D99594", 1.0), (0.5, "#C0504D", 1.0), (1.0, "#D99594", 1.0)]
    image, scale = page_image(doc)
    section = doc.sect
    x = round((section.ml + 180) * scale)
    top = round(section.mt * scale)
    greens = [QColor(image.pixel(x, top + round(y * scale))).green() for y in (2, 25, 50, 75, 98)]
    assert greens[0] > greens[1] > greens[2] < greens[3] < greens[4]
    assert abs(greens[2] - 0x50) < 6


@pytest.mark.parametrize(
    ("fill", "stops"),
    [
        ('<v:fill color2="black" type="gradient"/>', [(0.0, "#D99594"), (1.0, "#000000")]),
        ('<v:fill color2="black" focus="100%" type="gradient"/>', [(0, "#000000"), (1, "#D99594")]),
        ('<v:fill type="gradient"/>', [(0.0, "#D99594"), (1.0, "#FFFFFF")]),
        ('<v:fill color2="fill darken(0)" type="gradient"/>', [(0, "#D99594"), (1, "#000000")]),
        (
            '<v:fill colors="0 red;32768f lime;1 blue" type="gradient"/>',
            [(0.0, "#FF0000"), (0.5, "#00FF00"), (1.0, "#0000FF")],
        ),
    ],
)
def test_stops(tmp_path: Path, fill: str, stops: list[tuple[float, str]]) -> None:
    assert [(pos, color) for pos, color, _alpha in _fill(tmp_path, fill).stops] == stops


def test_angle_opacity_and_radial(tmp_path: Path) -> None:
    turned = _fill(
        tmp_path, '<v:fill opacity=".5" color2="red" o:opacity2="0" angle="-90" type="gradient"/>'
    )
    assert turned.angle == 0.0
    assert [alpha for _pos, _color, alpha in turned.stops] == [0.5, 0.0]
    radial = _fill(tmp_path, '<v:fill color2="red" focusposition=".5,.5" type="gradientRadial"/>')
    assert (radial.kind, radial.grad_type) == ("gradient", "circle")
    assert radial.fill_to_rect == (0.5, 0.5, 0.5, 0.5)


def test_other_fills_stay_as_they_were(tmp_path: Path) -> None:
    solid = _fill(tmp_path, '<v:fill opacity=".5" color2="red"/>')
    assert (solid.kind, solid.color, solid.alpha, solid.stops) == ("solid", "#D99594", 0.5, [])
    assert _fill(tmp_path, '<v:fill on="f" color2="red" type="gradient"/>').kind == "none"
    off = _fill(tmp_path, '<v:fill color2="red" type="gradient"/>', attrs='filled="f"')
    assert off.kind == "none"


def test_the_fill_is_saved_as_it_was(tmp_path: Path) -> None:
    doc = _doc(tmp_path, '<v:fill color2="#c0504d [3205]" focus="50%" type="gradient"/>')
    saved = saved_part(doc, "word/document.xml")
    assert b'color2="#c0504d [3205]"' in saved and b'focus="50%"' in saved
