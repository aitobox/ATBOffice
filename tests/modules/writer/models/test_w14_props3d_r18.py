# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The contour and the bevel of ``w14:props3d`` text (#1274)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath

from atboffice.drawing import scene3d_bevel
from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.models.text_effects import NS_W14, text_effects
from atboffice.modules.writer.views.text_warp import scaled_effects
from tests.modules.writer._word_r18 import docx, page_image, saved_part

CONTOUR = '<w14:contourClr><w14:srgbClr w14:val="92D050"/></w14:contourClr>'
BEVEL = '<w14:bevelT w14:w="38100" w14:h="38100" w14:prst="relaxedInset"/>'
EXTRUSION = (
    '<w14:extrusionClr><w14:schemeClr w14:val="accent2"><w14:lumMod w14:val="20000"/>'
    '<w14:lumOff w14:val="80000"/></w14:schemeClr></w14:extrusionClr>'
)
NUMBERS = (
    '<w14:ligatures w14:val="standard"/><w14:numForm w14:val="oldStyle"/>'
    '<w14:numSpacing w14:val="tabular"/>'
)


def _props(body: str = BEVEL + EXTRUSION + CONTOUR, contour: int = 25400) -> str:
    return (
        f'<w14:props3d w14:extrusionH="63500" w14:contourW="{contour}" '
        f'w14:prstMaterial="softEdge">{body}</w14:props3d>'
    )


def _doc(tmp_path: Path, effects: str) -> Any:
    body = (
        '<w:p><w:r><w:rPr><w:rFonts w:ascii="Arial" w:hAnsi="Arial"/><w:color w:val="D5DCE4"/>'
        f'<w:sz w:val="96"/>{effects}</w:rPr><w:t>Props3d</w:t></w:r></w:p>'
    )
    return read_docx(docx(tmp_path / "props.docx", body))


def _colors(image: QImage) -> dict[str, int]:
    found: dict[str, int] = {}
    for x in range(image.width() // 2):
        for y in range(image.height() // 3):
            name = image.pixelColor(x, y).name()
            found[name] = found.get(name, 0) + 1
    return found


def _effects(*items: str) -> dict:
    names = [item.split(":")[1].split(" ")[0] for item in items]
    return text_effects(
        {n: i.replace(" ", f' xmlns:w14="{NS_W14}" ', 1) for n, i in zip(names, items, strict=True)}
    )


def test_the_look_is_read() -> None:
    solid = _effects(_props())["solid"]
    assert (solid["contour_w"], solid["contour_color"]) == (2.0, "#92D050")
    assert solid["bevel_t"] == {"w": 3.0, "h": 3.0, "prst": "relaxedInset"}
    assert solid["extrusion_h"] == 5.0 and solid["material"] == "softEdge"
    light = (
        '<w14:scene3d ><w14:camera w14:prst="orthographicFront"/>'
        '<w14:lightRig w14:rig="threePt" w14:dir="l"/></w14:scene3d>'
    )
    assert _effects(light, _props())["solid"]["light_dir"] == "l"


@pytest.mark.parametrize("props", [_props("", 0), _props(EXTRUSION, 0), _props(CONTOUR, 0)])
def test_letters_without_contour_or_bevel_stay_plain(props: str) -> None:
    assert _effects(props) == {}


def test_lengths_are_scaled_without_changing_the_cached_look() -> None:
    effects = _effects(_props())
    scaled = scaled_effects(effects, 2.0, 11.0)["solid"]
    assert scaled["contour_w"] == 4.0 and scaled["bevel_t"]["w"] == 6.0
    assert effects["solid"]["contour_w"] == 2.0 and effects["solid"]["bevel_t"]["w"] == 3.0


def test_the_letters_have_a_green_contour_and_shaded_rims(qapp: Any, tmp_path: Path) -> None:
    colors = _colors(page_image(_doc(tmp_path, _props()))[0])
    plain = _colors(page_image(_doc(tmp_path, ""))[0])
    assert colors.get("#92d050", 0) > 500
    assert "#92d050" not in plain
    # The rims are darker than the pale letters without them.
    darkest = min(QColor(c).lightness() for c in plain)
    shaded = sum(
        n
        for c, n in colors.items()
        if QColor(c).hslSaturation() < 90 and QColor(c).lightness() < darkest - 20
    )
    assert shaded > 200


def test_the_contour_does_not_show_through_the_letters(qapp: Any, tmp_path: Path) -> None:
    fill = (
        '<w14:textFill><w14:solidFill><w14:srgbClr w14:val="0000FF"><w14:alpha w14:val="60000"/>'
        "</w14:srgbClr></w14:solidFill></w14:textFill>"
    )
    colors = _colors(page_image(_doc(tmp_path, fill + _props(CONTOUR)))[0])
    assert colors.get("#92d050", 0) > 500
    assert colors.get("#9999ff", 0) > 500  # blue on white paper


def test_all_of_it_survives_saving(qapp: Any, tmp_path: Path) -> None:
    saved = saved_part(_doc(tmp_path, _props() + NUMBERS), "word/document.xml")
    for piece in (
        b'w14:contourW="25400"',
        b'w14:prst="relaxedInset"',
        b"extrusionClr",
        b'w14:ligatures w14:val="standard"',
        b'w14:numForm w14:val="oldStyle"',
        b'w14:numSpacing w14:val="tabular"',
    ):
        assert piece in saved


def test_a_bevel_is_drawn_once_wherever_it_is(qapp: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    drawn: list[int] = []
    real = scene3d_bevel._outlines
    monkeypatch.setattr(scene3d_bevel, "_layers", type(scene3d_bevel._layers)())
    monkeypatch.setattr(scene3d_bevel, "_outlines", lambda p: drawn.append(1) or real(p))
    solid = {"bevel_t": {"w": 3.0, "h": 3.0}}

    def paint(x: float, color: str) -> QImage:
        image = QImage(120, 60, QImage.Format.Format_RGB32)
        image.fill(QColor("white"))
        path = QPainterPath()
        path.addEllipse(x, 10.0, 40.0, 40.0)
        painter = QPainter(image)
        assert scene3d_bevel.paint_bevel(painter, path, solid, QColor(color))
        painter.end()
        return image

    first = paint(10.0, "#4F81BD")
    assert paint(10.0, "#4F81BD") == first
    assert paint(50.0, "#4F81BD").copy(40, 0, 80, 60) == first.copy(0, 0, 80, 60)
    assert len(drawn) == 1
    assert paint(10.0, "#FF0000") != first
    assert len(drawn) == 2
