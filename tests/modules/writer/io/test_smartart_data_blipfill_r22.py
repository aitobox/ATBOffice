# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The pictures in the shapes of a SmartArt diagram without a drawing show in Quire (#1385)."""

from __future__ import annotations

import math
import zipfile
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QBuffer, QRectF
from PySide6.QtGui import QColor, QImage

from atboffice.drawing.diagram_data import layout_data_model
from atboffice.drawing.dml import DmlFill
from atboffice.drawing.effect_painter import shadow_brush
from atboffice.drawing.shape_style import cast_shadow
from atboffice.modules.writer.io.docx_graphics import smartart_from_data
from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.models.drawing import ShapeItem
from atboffice.vfs import etree as ET
from tests.modules.writer._word_r18 import docx, page_image, shapes

A = "http://schemas.openxmlformats.org/drawingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
DGM = "http://schemas.openxmlformats.org/drawingml/2006/diagram"
LAYOUTS = "urn:microsoft.com/office/officeart/2005/8/layout/"
THEME = {"accent1": "#4F81BD", "lt1": "#FFFFFF", "dk1": "#000000"}
STRETCHED = "<a:stretch><a:fillRect/></a:stretch>"
TILED = '<a:tile tx="0" ty="0" sx="100000" sy="100000" flip="none" algn="tl"/>'
#: The shadow below the third circle of ``SmartArt1.docx``.
SHADOW = (
    '<a:effectLst><a:outerShdw blurRad="76200" dist="12700" dir="2700000" sy="-23000" '
    'kx="-800400" algn="bl" rotWithShape="0"><a:prstClr val="black"><a:alpha val="20000"/>'
    "</a:prstClr></a:outerShdw></a:effectLst>"
)
DATA_RELS = (
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    f'<Relationship Id="rId1" Type="{R}/image" Target="../media/image1.png"/>'
    f'<Relationship Id="rId2" Type="{R}/image" Target="../media/image2.png"/></Relationships>'
)


def _png(color: str, alpha: int = 255) -> bytes:
    image = QImage(8, 8, QImage.Format.Format_ARGB32)
    shade = QColor(color)
    shade.setAlpha(alpha)
    image.fill(shade)
    buffer = QBuffer()
    buffer.open(QBuffer.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(buffer.data().data())


def _blip(rid: str, how: str = STRETCHED) -> str:
    return f'<a:blipFill><a:blip r:embed="{rid}"/>{how}</a:blipFill>'


def _data(looks: list[str], shown: dict[int, str] | None = None) -> str:
    """Items with ``looks`` of their own; ``shown`` has those of their shapes."""
    points, links = ['<dgm:pt modelId="doc" type="doc"/>'], []
    for i, look in enumerate(looks):
        points.append(
            f'<dgm:pt modelId="{i}"><dgm:prSet/><dgm:spPr>{look}</dgm:spPr>'
            f"<dgm:t><a:p><a:r><a:t>{i + 1}</a:t></a:r></a:p></dgm:t></dgm:pt>"
            f'<dgm:pt modelId="p{i}" type="pres"><dgm:prSet presAssocID="{i}" presName="node" '
            f'presStyleLbl="node1"/><dgm:spPr>{(shown or {}).get(i, "")}</dgm:spPr></dgm:pt>'
        )
        links.append(f'<dgm:cxn modelId="l{i}" srcId="doc" destId="{i}" srcOrd="{i}"/>')
    return (
        f'<dgm:dataModel xmlns:dgm="{DGM}" xmlns:a="{A}" xmlns:r="{R}">'
        f"<dgm:ptLst>{''.join(points)}</dgm:ptLst><dgm:cxnLst>{''.join(links)}</dgm:cxnLst>"
        "</dgm:dataModel>"
    )


def _file(path: Path, data: str, layout: str = "equation1", rels: str | None = DATA_RELS) -> Path:
    body = (
        '<w:p><w:r><w:drawing><wp:inline><wp:extent cx="2540000" cy="1270000"/>'
        '<wp:docPr id="1" name="Diagram 1"/><a:graphic>'
        f'<a:graphicData uri="{DGM}"><dgm:relIds xmlns:dgm="{DGM}" r:dm="rId91" r:lo="rId92"/>'
        "</a:graphicData></a:graphic></wp:inline></w:drawing></w:r></w:p>"
    )
    parts: dict[str, str | bytes] = {
        "word/diagrams/data1.xml": data,
        "word/diagrams/layout1.xml": f'<dgm:layoutDef xmlns:dgm="{DGM}" '
        f'uniqueId="{LAYOUTS}{layout}"/>',
        "word/media/image1.png": _png("#FF0000"),
        "word/media/image2.png": _png("#00FF00"),
        "word/media/other.png": _png("#0000FF"),
    }
    if rels is not None:
        parts["word/diagrams/_rels/data1.xml.rels"] = rels
    # The document has an ``rId1`` of its own, which is not the one that is meant.
    of_document = {
        "rId1": ("image", "media/other.png"),
        "rId91": ("diagramData", "diagrams/data1.xml"),
        "rId92": ("diagramLayout", "diagrams/layout1.xml"),
    }
    return docx(path, body, parts, of_document)


def _items(path: Path) -> list[ShapeItem]:
    (group,) = shapes(read_docx(path))
    return [c.item for c in group.children if isinstance(c.item, ShapeItem)]


def test_pictures_are_found_by_the_relationships_of_the_data(qapp: Any, tmp_path: Path) -> None:
    data = _data([_blip("rId1"), _blip("rId2", TILED) + SHADOW, ""])
    one, _plus, two, _equals, three = _items(_file(tmp_path / "a.docx", data))
    assert (one.fill.image_bytes, one.fill.blip_tile) == (_png("#FF0000"), False)
    assert (two.fill.image_bytes, two.fill.blip_tile) == (_png("#00FF00"), True)
    assert three.fill.kind == "solid"
    shadow = two.raw_data["shadow"]
    assert shadow["alpha"] == pytest.approx(0.2)
    assert shadow["matrix"][3] == pytest.approx(-0.23)
    assert shadow["origin"] == (-0.5, 0.5)


def test_the_picture_is_painted(qapp: Any, tmp_path: Path) -> None:
    def red(name: str, look: str) -> int:
        image, _scale = page_image(read_docx(_file(tmp_path / name, _data([look, "", ""]))))
        colors = (image.pixelColor(x, y) for y in range(image.height()) for x in range(300))
        return sum(c.red() > 240 and c.green() < 20 and c.blue() < 20 for c in colors)

    assert red("a.docx", _blip("rId1")) > 500
    assert red("b.docx", "") == 0


def test_what_is_set_for_the_shape_goes_before_the_item(qapp: Any, tmp_path: Path) -> None:
    data = _data([_blip("rId1"), "", ""], {0: _blip("rId2")})
    assert _items(_file(tmp_path / "a.docx", data))[0].fill.image_bytes == _png("#00FF00")
    # A place alone says nothing about the look.
    data = _data([_blip("rId1"), "", ""], {0: '<a:prstGeom prst="rect"/>'})
    assert _items(_file(tmp_path / "b.docx", data))[0].fill.image_bytes == _png("#FF0000")


@pytest.mark.parametrize(("rid", "rels"), [("rId7", DATA_RELS), ("rId1", None)])
@pytest.mark.parametrize("layout", ["equation1", "cycle7"])
def test_a_picture_that_is_not_there_keeps_the_colour(
    qapp: Any, tmp_path: Path, rid: str, rels: str | None, layout: str
) -> None:
    path = _file(tmp_path / "a.docx", _data([_blip(rid), "", ""]), layout, rels)
    assert _items(path)[0].fill.kind == "solid"
    page_image(read_docx(path))


@pytest.mark.parametrize("layout", ["radial5", "vList5", "cycle7", "hierarchy2", "process1", "x"])
def test_the_other_layouts_show_it_too(qapp: Any, tmp_path: Path, layout: str) -> None:
    items = _items(_file(tmp_path / "a.docx", _data([_blip("rId1"), ""]), layout))
    assert [i.fill.image_bytes for i in items if i.fill.kind == "blip"] == [_png("#FF0000")]


def test_places_and_texts_do_not_change(qapp: Any) -> None:
    def places(look: str, layout: str) -> list[tuple[Any, ...]]:
        boxes = layout_data_model(ET.fromstring(_data([look, "", ""])), layout, 300.0, 150.0)
        return [(b.x, b.y, b.w, b.h, b.geometry, b.lines, b.font_size) for b in boxes]

    for layout in ("equation1", "radial5", "vList5", "cycle7", "hierarchy2", "process1", ""):
        assert places(_blip("rId1"), layout) == places("", layout)


def test_without_a_resolver_the_diagram_looks_as_before() -> None:
    data = ET.fromstring(_data([_blip("rId1"), "", ""]))
    group = smartart_from_data(data, LAYOUTS + "equation1", 200.0, 100.0, THEME)
    assert group is not None
    assert {c.item.fill.kind for c in group.children} == {"solid"}


def test_saving_keeps_the_diagram_as_it_was(qapp: Any, tmp_path: Path) -> None:
    data = _data([_blip("rId1"), _blip("rId2", TILED) + SHADOW, ""])
    source, saved = _file(tmp_path / "a.docx", data), tmp_path / "b.docx"
    write_docx(read_docx(source), saved)
    with zipfile.ZipFile(source) as old, zipfile.ZipFile(saved) as new:
        assert set(old.namelist()) <= set(new.namelist())
        for name in old.namelist():
            if name.startswith(("word/diagrams/", "word/media/")):
                assert new.read(name) == old.read(name), name


def _shadow(attrs: str) -> dict[str, Any] | None:
    return cast_shadow(
        ET.fromstring(
            f'<spPr xmlns:a="{A}"><a:effectLst><a:outerShdw {attrs}/></a:effectLst></spPr>'
        )
    )


def test_a_shadow_that_is_scaled_or_slanted() -> None:
    assert _shadow('dist="12700"') is None
    assert cast_shadow(None) is None
    found = _shadow('sy="-23000" kx="-800400" algn="bl"')
    assert found is not None
    slant = math.tan(math.radians(-800400 / 60000))
    assert found["matrix"] == pytest.approx((1.0, slant, 0.0, -0.23, 0.0, 0.0))
    for algn, origin in {"ctr": (0, 0), "t": (0, -0.5), "r": (0.5, 0), "tr": (0.5, -0.5)}.items():
        assert (_shadow(f'sx="50000" algn="{algn}"') or {})["origin"] == origin
    assert (_shadow('sx="50000"') or {})["origin"] == (0.0, 0.5)


def test_a_see_through_picture_casts_less_shadow(qapp: Any) -> None:
    rect, color = QRectF(10.0, 20.0, 80.0, 40.0), QColor(0, 0, 0, 200)
    clear = shadow_brush(DmlFill(kind="blip", image_bytes=_png("#FF0000", 0)), color, rect)
    assert clear is not None
    assert clear.textureImage().pixelColor(4, 4).alpha() == 0
    solid = shadow_brush(DmlFill(kind="blip", image_bytes=_png("#FF0000")), color, rect)
    assert solid is not None
    assert solid.textureImage().pixelColor(4, 4) == color
    for fill in (
        DmlFill(kind="blip"),
        DmlFill(kind="blip", image_bytes=_png("#FF0000", 0), blip_tile=True),
        DmlFill(kind="blip", image_bytes=_png("#FF0000", 0), fill_rect=(0.1, 0.0, 0.0, 0.0)),
    ):
        assert shadow_brush(fill, color, rect) is None
