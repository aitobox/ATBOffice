# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#975: connectors stay ``<p:cxnSp>`` when their slide is edited, and lines stay ``<p:sp>``."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest

from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.io.pptx_writer import write_pptx
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.models.text import TextBody
from atboffice.vfs import etree as ET

CRAFT = Path(__file__).parents[2] / "docs" / "powerpoint" / "craft"
ONE = CRAFT / "libreoffice__0aa086bff1a1__lineStyle.pptx"
MANY = CRAFT / "libreoffice__aa658400850f__tdf100491.pptx"
SLIDE = "ppt/slides/slide1.xml"
NS = {
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
}
_XFRM = '<a:xfrm flipV="1"><a:off x="12700" y="12700"/><a:ext cx="914400" cy="457200"/></a:xfrm>'
_LINE = '<a:prstGeom prst="line"><a:avLst/></a:prstGeom>'
_LN = (
    '<a:ln w="25400"><a:solidFill><a:srgbClr val="FF0000"/></a:solidFill>'
    '<a:prstDash val="dash"/><a:tailEnd type="triangle"/></a:ln>'
    '<a:effectLst><a:softEdge rad="12700"/></a:effectLst>'
)
_CUSTOM = (
    '<a:custGeom><a:avLst/><a:gdLst/><a:ahLst/><a:cxnLst/><a:rect l="0" t="0" r="r" b="b"/>'
    '<a:pathLst><a:path w="100" h="100"><a:moveTo><a:pt x="0" y="0"/></a:moveTo>'
    '<a:lnTo><a:pt x="100" y="100"/></a:lnTo></a:path></a:pathLst></a:custGeom>'
)


def _slide(data: bytes) -> ET.Element:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return ET.fromstring(zf.read(SLIDE))


def _with(xml: str) -> bytes:
    """The one-connector deck with ``xml`` at the end of its shape tree."""
    out = io.BytesIO()
    with zipfile.ZipFile(ONE) as src, zipfile.ZipFile(out, "w") as dst:
        for name in src.namelist():
            data = src.read(name)
            if name == SLIDE:
                data = data.replace(b"</p:spTree>", xml.encode() + b"</p:spTree>")
            dst.writestr(name, data)
    return out.getvalue()


def _connector(geometry: str, ends: str = "") -> str:
    return (
        '<p:cxnSp><p:nvCxnSpPr><p:cNvPr id="90" name="Probe"/>'
        f"<p:cNvCxnSpPr>{ends}</p:cNvCxnSpPr><p:nvPr/></p:nvCxnSpPr>"
        f"<p:spPr>{_XFRM}{geometry}{_LN}</p:spPr></p:cxnSp>"
    )


def _edit(pres: Presentation) -> None:
    shape = Shape(id="new_box", type="text", x=10, y=10, text=TextBody.from_text("Unrelated"))
    pres.slides[0].shapes.append(shape)


def _probe(root: ET.Element) -> ET.Element:
    return next(
        el.getparent().getparent()
        for el in root.iter(f"{{{NS['p']}}}cNvPr")
        if el.get("name") == "Probe"
    )


@pytest.mark.parametrize(("fixture", "count"), [(ONE, 1), (MANY, 16)], ids=["one", "many"])
def test_unglued_line_connectors_stay_connectors(fixture: Path, count: int) -> None:
    data = fixture.read_bytes()
    lines = len(_slide(data).findall(".//p:sp", NS))
    for round_ in range(1, 3):
        pres = read_pptx(data)
        _edit(pres)
        data = write_pptx(pres)
        root = _slide(data)
        assert len(root.findall(".//p:cxnSp", NS)) == count
        assert len(root.findall(".//p:sp", NS)) == lines + round_


def test_connector_keeps_its_theme_effect() -> None:
    pres = read_pptx(ONE.read_bytes())
    _edit(pres)
    (cxn,) = _slide(write_pptx(pres)).findall(".//p:cxnSp", NS)
    assert [ET.QName(el).localname for el in cxn] == ["nvCxnSpPr", "spPr", "style"]
    assert cxn.find("p:style/a:effectRef", NS).get("idx") == "1"


@pytest.mark.parametrize("geometry", [_LINE, _CUSTOM], ids=["line", "custom"])
def test_connector_properties_keep_schema_order(geometry: str) -> None:
    pres = read_pptx(_with(_connector(geometry)))
    _edit(pres)
    cxn = _probe(_slide(write_pptx(pres)))
    assert ET.QName(cxn).localname == "cxnSp"
    names = [ET.QName(el).localname for el in cxn.find("p:spPr", NS)]
    kind = "custGeom" if geometry == _CUSTOM else "prstGeom"
    assert [n for n in names if n != "noFill"] == ["xfrm", kind, "ln", "effectLst"]
    assert cxn.find("p:spPr/a:xfrm", NS).get("flipV") == "1"
    assert cxn.find("p:spPr/a:ln/a:prstDash", NS).get("val") == "dash"
    assert cxn.find("p:spPr/a:ln/a:tailEnd", NS).get("type") == "triangle"


def test_glued_connector_keeps_its_ends() -> None:
    pres = read_pptx(_with(_connector(_LINE, '<a:stCxn id="9" idx="2"/>')))
    _edit(pres)
    root = _slide(write_pptx(pres))
    other = next(el for el in root.iter(f"{{{NS['p']}}}cNvPr") if "Connector 8" in el.get("name"))
    start = _probe(root).find("p:nvCxnSpPr/p:cNvCxnSpPr/a:stCxn", NS)
    assert (start.get("id"), start.get("idx")) == (other.get("id"), "2")


def test_plain_line_shape_does_not_become_a_connector() -> None:
    line = (
        '<p:sp><p:nvSpPr><p:cNvPr id="90" name="Probe"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>'
        f"<p:spPr>{_XFRM}{_LINE}{_LN}</p:spPr></p:sp>"
    )
    pres = read_pptx(_with(line))
    _edit(pres)
    assert ET.QName(_probe(_slide(write_pptx(pres)))).localname == "sp"


def test_connector_somebody_typed_into_keeps_the_text() -> None:
    pres = read_pptx(ONE.read_bytes())
    pres.slides[0].shapes[0].text = TextBody.from_text("Label")
    root = _slide(write_pptx(pres))
    assert root.find(".//p:cxnSp", NS) is None
    assert root.findtext(".//a:t", namespaces=NS) == "Label"


def test_connector_kind_survives_copies() -> None:
    shape = read_pptx(ONE.read_bytes()).slides[0].shapes[0]
    assert shape.cxn and Shape.from_dict(shape.to_dict()).cxn
    assert "cxn" not in Shape(id="s", geom="line").to_dict()
