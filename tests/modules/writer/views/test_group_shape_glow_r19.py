# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Glow and shadow of a group of shapes as a whole (#1298)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.views.canvas_object_commands import _set_shadow
from atboffice.modules.writer.views.shape_painter import paint_shape
from tests.modules.writer._word_r18 import docx, saved_part, shapes

WPG = "http://schemas.microsoft.com/office/word/2010/wordprocessingGroup"
GLOW = '<a:glow rad="254000"><a:srgbClr val="FF8000"/></a:glow>'  # 20 pt
SHADOW = '<a:outerShdw dist="254000" dir="0"><a:srgbClr val="008000"/></a:outerShdw>'
BLUE = '<a:solidFill><a:srgbClr val="0000FF"/></a:solidFill>'
MARGIN = 50


def _emu(points: float) -> int:
    return round(points * 12700)


def _xfrm(x: float, y: float, w: float, h: float, more: str = "", attrs: str = "") -> str:
    return (
        f'<a:xfrm{attrs}><a:off x="{_emu(x)}" y="{_emu(y)}"/>'
        f'<a:ext cx="{_emu(w)}" cy="{_emu(h)}"/>{more}</a:xfrm>'
    )


def _member(x: float, y: float, w: float, h: float, look: str = BLUE, attrs: str = "") -> str:
    return (
        f"<wps:wsp><wps:cNvSpPr/><wps:spPr>{_xfrm(x, y, w, h, attrs=attrs)}"
        f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom>{look}<a:ln><a:noFill/></a:ln></wps:spPr>'
        "<wps:bodyPr/></wps:wsp>"
    )


def _group(members: str, effects: str, tag: str = "wgp", attrs: str = "") -> str:
    inner = f'<a:chOff x="0" y="0"/><a:chExt cx="{_emu(100)}" cy="{_emu(100)}"/>'
    listed = f"<a:effectLst>{effects}</a:effectLst>" if effects else ""
    return (
        f'<wpg:{tag} xmlns:wpg="{WPG}"><wpg:cNvGrpSpPr/><wpg:grpSpPr>'
        f"{_xfrm(0, 0, 100, 100, inner, attrs)}{listed}</wpg:grpSpPr>{members}</wpg:{tag}>"
    )


def _doc(tmp_path: Path, group: str) -> Any:
    size = f'cx="{_emu(100)}" cy="{_emu(100)}"'
    body = (
        f"<w:p><w:r><w:drawing><wp:inline><wp:extent {size}/>"
        f'<wp:docPr id="1" name="Group"/><a:graphic><a:graphicData uri="{WPG}">{group}'
        "</a:graphicData></a:graphic></wp:inline></w:drawing></w:r></w:p>"
    )
    return read_docx(docx(tmp_path / "group.docx", body))


def _paint(doc: Any) -> QImage:
    side = 100 + 2 * MARGIN
    image = QImage(side, side, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    paint_shape(painter, shapes(doc)[0], QRectF(MARGIN, MARGIN, 100, 100), 1.0)
    painter.end()
    return image


def _at(image: QImage, x: float, y: float) -> str:
    return image.pixelColor(int(x + MARGIN), int(y + MARGIN)).name()


def _glows(image: QImage, x: float, y: float) -> bool:
    """Whether the spot is orange, which the blur may have made a little lighter."""
    red, green, blue, _alpha = image.pixelColor(int(x + MARGIN), int(y + MARGIN)).getRgb()
    return red == 255 and 128 <= green < 150 and blue < 40


TWO = _member(0, 40, 30, 20) + _member(70, 40, 30, 20)


def test_the_glow_runs_round_the_members(qapp: Any, tmp_path: Path) -> None:
    doc = _doc(tmp_path, _group(TWO, GLOW))
    assert shapes(doc)[0].raw_data["glow"]["rad"] == pytest.approx(20.0)
    image = _paint(doc)
    for x, y in ((15, 37), (85, 63), (-3, 50), (103, 50)):
        assert _glows(image, x, y)
    assert _at(image, 15, 50) == _at(image, 85, 50) == "#0000ff"  # under the members
    # Round the members and not round the box of the group.
    assert _at(image, 50, 5) == _at(image, 50, 95) == "#ffffff"


def test_the_shadow_falls_beside_them(qapp: Any, tmp_path: Path) -> None:
    image = _paint(_doc(tmp_path, _group(TWO, SHADOW)))
    assert _at(image, 40, 50) == _at(image, 110, 50) == "#008000"
    assert _at(image, 15, 50) == "#0000ff"
    assert _at(image, 60, 50) == "#ffffff"


def test_overlapping_members_glow_as_one(qapp: Any, tmp_path: Path) -> None:
    half = (
        '<a:glow rad="254000"><a:srgbClr val="FF0000"><a:alpha val="50000"/></a:srgbClr></a:glow>'
    )
    empty = _member(20, 20, 40, 60, "<a:noFill/>")
    apart = _paint(_doc(tmp_path, _group(_member(20, 20, 40, 60) + empty, half)))
    alone = _paint(_doc(tmp_path, _group(_member(20, 20, 40, 60), half)))
    both = _paint(_doc(tmp_path, _group(_member(20, 20, 40, 60) * 2, half)))
    assert apart == alone == both


def test_turned_and_nested_members_take_part(qapp: Any, tmp_path: Path) -> None:
    turned = _member(10, 45, 80, 10, attrs=' rot="5400000"')
    image = _paint(_doc(tmp_path, _group(_group(turned, "", "grpSp"), GLOW)))
    assert _glows(image, 50, 6)  # it stands upright
    assert _at(image, 8, 50) == "#ffffff"


def test_a_mirrored_group_glows_where_its_members_are(qapp: Any, tmp_path: Path) -> None:
    group = _group(_member(0, 40, 30, 20), GLOW, attrs=' flipH="1"')
    image = _paint(_doc(tmp_path, group))
    assert _at(image, 85, 50) == "#0000ff"
    assert _glows(image, 85, 37)
    assert _at(image, 15, 37) == "#ffffff"


def test_groups_without_effects_are_painted_as_before(
    qapp: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from atboffice.modules.writer.views import shape_painter

    doc = _doc(tmp_path, _group(TWO, ""))
    assert not shapes(doc)[0].raw_data
    monkeypatch.setattr(shape_painter, "_group_outline", None)  # not even asked for
    assert _at(_paint(doc), 15, 37) == "#ffffff"


def test_the_effects_are_saved_as_they_were(qapp: Any, tmp_path: Path) -> None:
    saved = saved_part(_doc(tmp_path, _group(TWO, GLOW + SHADOW)), "word/document.xml")
    assert saved.count(b'<a:glow rad="254000"') == saved.count(b"<a:outerShdw ") == 1


@pytest.mark.parametrize("effects", ["", GLOW, GLOW + SHADOW])
def test_a_shadow_switched_on_or_off_is_saved(qapp: Any, tmp_path: Path, effects: str) -> None:
    doc = _doc(tmp_path, _group(TWO, effects))
    group = shapes(doc)[0]
    on = "shadow" not in group.raw_data
    _set_shadow(group, on)
    out = tmp_path / "again.docx"
    write_docx(doc, out)
    again = shapes(read_docx(out))[0]
    assert ("shadow" in again.raw_data) == on
    assert ("glow" in again.raw_data) == bool(effects)
    assert len(again.children) == 2


def test_a_group_made_in_quire_saves_its_effects(qapp: Any, tmp_path: Path) -> None:
    doc = _doc(tmp_path, _group(TWO, GLOW + SHADOW))
    shapes(doc)[0].raw_xml = None
    out = tmp_path / "again.docx"
    write_docx(doc, out)
    assert set(shapes(read_docx(out))[0].raw_data) == {"glow", "shadow"}


def test_the_other_effects_of_a_group_are_kept(qapp: Any, tmp_path: Path) -> None:
    inner = '<a:innerShdw dist="12700"><a:srgbClr val="000000"/></a:innerShdw>'
    doc = _doc(tmp_path, _group(TWO, GLOW + inner + '<a:softEdge rad="12700"/>'))
    _set_shadow(shapes(doc)[0], True)
    saved = saved_part(doc, "word/document.xml")
    places = [saved.index(tag) for tag in (b"<a:glow", b"<a:innerSh", b"<a:outerSh", b"<a:softE")]
    assert places == sorted(places)


def test_a_drawing_canvas_leaves_the_effects_of_its_shapes(qapp: Any, tmp_path: Path) -> None:
    wpc = "http://schemas.microsoft.com/office/word/2010/wordprocessingCanvas"
    member = _member(0, 40, 30, 20, BLUE).replace(
        "</wps:spPr>", f"<a:effectLst>{GLOW}</a:effectLst></wps:spPr>"
    )
    canvas = f'<wpc:wpc xmlns:wpc="{wpc}"><wpc:bg/><wpc:whole/>{member}{member}</wpc:wpc>'
    doc = _doc(tmp_path, canvas)
    _set_shadow(shapes(doc)[0], True)
    saved = saved_part(doc, "word/document.xml")
    assert saved.count(b"<a:glow ") == 2
    assert b"outerShdw" not in saved
