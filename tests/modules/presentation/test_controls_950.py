# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#950: ActiveX controls stay live controls when their slide is edited."""

from __future__ import annotations

import copy
import io
import re
import zipfile
from pathlib import Path

from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.io.pptx_writer import write_pptx
from atboffice.modules.presentation.io.source_controls import move_vml_shape
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.shape import Line, Shape
from atboffice.modules.presentation.models.slide import dup_slide
from atboffice.modules.presentation.models.text import TextBody
from atboffice.vfs import etree as ET
from atboffice.vfs.opc import SourcePackage

CRAFT = Path(__file__).parents[2] / "docs" / "powerpoint" / "craft"
ACTIVEX = CRAFT / "libreoffice__25ebbdaea528__control_background_color.pptx"
SLIDE = "ppt/slides/slide1.xml"
VML = "ppt/drawings/vmlDrawing1.vml"
NS = {
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
}


def _parts(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        assert len(zf.namelist()) == len(set(zf.namelist()))
        return {name: zf.read(name) for name in zf.namelist()}


def _slide(data: bytes, name: str = SLIDE) -> ET.Element:
    return ET.fromstring(_parts(data)[name])


def _edit(pres: Presentation, slide: int = 0) -> None:
    shape = Shape(id="new_box", type="text", x=10, y=10, text=TextBody.from_text("Unrelated"))
    pres.slides[slide].shapes.append(shape)


def _controls(data: bytes, name: str = SLIDE) -> list[ET.Element]:
    return _slide(data, name).findall("p:cSld/p:controls/*", NS)


def _normal(entry: ET.Element) -> bytes:
    """An entry without the shape ids, which are given out anew."""
    entry = ET.fromstring(ET.tostring(entry, with_tail=False))
    for el in entry.iter(f"{{{NS['p']}}}cNvPr"):
        el.set("id", "")
    return bytes(ET.tostring(entry, method="c14n"))


def _preview(pres: Presentation, name: str) -> Shape:
    return next(s for s in pres.slides[0].shapes if s.name == name)


def test_activex_controls_survive_an_unrelated_edit() -> None:
    source = ACTIVEX.read_bytes()
    before = _controls(source)
    assert len(before) == 26
    data = source
    for _round in range(3):
        pres = read_pptx(data)
        assert sum(s.type == "image" for s in pres.slides[0].shapes) == 26
        _edit(pres)
        data = write_pptx(pres)
    root = _slide(data)
    assert [_normal(e) for e in _controls(data)] == [_normal(e) for e in before]
    assert root.findall("p:cSld/p:spTree/p:pic", NS) == []
    order = [ET.QName(el).localname for el in root.find("p:cSld", NS)]
    assert order.index("controls") == order.index("spTree") + 1
    ids = [el.get("id") for el in root.iter(f"{{{NS['p']}}}cNvPr")]
    assert len(ids) == len(set(ids))

    old, new = _parts(source), _parts(data)
    assert set(old) == set(new)
    for name in old:
        if name.startswith(("ppt/activeX/", "ppt/media/", "ppt/drawings/")):
            assert new[name] == old[name], name


def test_control_relationships_lead_to_the_same_parts() -> None:
    pres = read_pptx(ACTIVEX)
    _edit(pres)
    data = write_pptx(pres)

    def targets(raw: bytes) -> list[str]:
        package = SourcePackage.from_bytes(raw)
        rels = {r.id: r.resolve_target(SLIDE) for r in package.get_relationships(SLIDE)}
        return [
            rels[value]
            for entry in _controls(raw)
            for el in entry.iter()
            for key, value in el.attrib.items()
            if key.startswith(f"{{{NS['r']}}}")
        ]

    assert targets(data) == targets(ACTIVEX.read_bytes())


def test_deleted_control_preview_removes_its_control_only() -> None:
    pres = read_pptx(ACTIVEX)
    assert pres.slides[0].remove_shape(_preview(pres, "CheckBox2").id)
    names = [e.find(".//p:control", NS).get("name") for e in _controls(write_pptx(pres))]
    assert len(names) == 25
    assert "CheckBox2" not in names


def test_moved_and_renamed_control_takes_the_change_along() -> None:
    pres = read_pptx(ACTIVEX)
    shape = _preview(pres, "CheckBox1")
    shape.x, shape.y, shape.w, shape.h = 100.0, 120.5, 200.0, 50.0
    shape.name, shape.alt = "Agree", "I agree"
    data = write_pptx(pres)
    entry = _controls(data)[0]
    assert {c.get("name") for c in entry.iter(f"{{{NS['p']}}}control")} == {"Agree"}
    assert entry.find(".//p:cNvPr", NS).get("descr") == "I agree"
    off, ext = entry.find(".//a:off", NS), entry.find(".//a:ext[@cx]", NS)
    assert (off.get("x"), off.get("y")) == ("1270000", "1530350")
    assert (ext.get("cx"), ext.get("cy")) == ("2540000", "635000")

    old, new = _parts(ACTIVEX.read_bytes())[VML], _parts(data)[VML]
    style = b"position:absolute;left:100pt;top:120.5pt;width:200pt;height:50pt"
    assert new.count(style) == 1
    was = b"position:absolute;left:81pt;top:93pt;width:152pt;height:40pt"
    assert new.replace(style, was) == old
    again = _preview(read_pptx(data), "Agree")
    assert (again.x, again.y, again.w, again.h) == (100.0, 120.5, 200.0, 50.0)


def test_control_with_a_border_is_saved_as_the_picture_it_became() -> None:
    pres = read_pptx(ACTIVEX)
    _preview(pres, "CheckBox1").line = Line(color="#FF0000", width=3.0)
    data = write_pptx(pres)
    assert len(_controls(data)) == 25
    assert len(_slide(data).findall("p:cSld/p:spTree/p:pic", NS)) == 1


def test_duplicated_control_and_slide_show_pictures() -> None:
    pres = read_pptx(ACTIVEX)
    copied = copy.deepcopy(_preview(pres, "CheckBox1"))
    copied.id = "copy"
    pres.slides[0].shapes.append(copied)
    pres.slides.append(dup_slide(pres.slides[0]))
    data = write_pptx(pres)
    assert len(_controls(data)) == 26
    assert len(_slide(data).findall("p:cSld/p:spTree/p:pic", NS)) == 1
    second = _slide(data, "ppt/slides/slide2.xml")
    assert second.find("p:cSld/p:controls", NS) is None
    assert len(second.findall("p:cSld/p:spTree/p:pic", NS)) == 27
    assert set(_parts(data)) - set(_parts(ACTIVEX.read_bytes())) == {
        "ppt/slides/slide2.xml",
        "ppt/slides/_rels/slide2.xml.rels",
    }


def test_control_without_a_preview_picture_is_kept() -> None:
    parts = _parts(ACTIVEX.read_bytes())
    xml = parts[SLIDE].decode()
    bare = re.search(r"<p:control spid=[^>]*/>", xml)
    assert bare is not None
    parts[SLIDE] = re.sub(
        r"<p:controls>.*</p:controls>", f"<p:controls>{bare[0]}</p:controls>", xml
    ).encode()
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zf:
        for name, content in parts.items():
            zf.writestr(name, content)
    pres = read_pptx(out.getvalue())
    assert pres.slides[0].shapes == []
    _edit(pres)
    (entry,) = _controls(write_pptx(pres))
    assert (entry.get("spid"), entry.get("name")) == ("1137", "CheckBox1")


def test_target_outside_the_package_does_not_fail_the_save() -> None:
    parts = _parts(ACTIVEX.read_bytes())
    rels = "ppt/slides/_rels/slide1.xml.rels"
    kind = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image"
    bad = f'<Relationship Id="rId900" Type="{kind}" Target="../../../../x.png"/></Relationships>'
    parts[rels] = parts[rels].replace(b"</Relationships>", bad.encode())
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zf:
        for name, content in parts.items():
            zf.writestr(name, content)
    pres = read_pptx(out.getvalue())
    _edit(pres)
    shape = _preview(pres, "CheckBox1")
    shape.line = Line(color="#FF0000", width=3.0)
    assert len(_controls(write_pptx(pres))) == 25


def test_vml_control_shape_moves_alone() -> None:
    vml = (
        b'<v:shape id="A" o:spid="_x0000_s11" style=\'left:1pt;top:2pt;width:3pt;height:4pt\'>'
        b"<![if gte mso 9]>\xff<![endif]></v:shape>"
        b"<v:shape id=\"_x0000_s1\" style='margin-left:9pt;left:1pt;top:2pt;width:3pt;height:4pt'/>"
    )
    moved = move_vml_shape(vml, "_x0000_s1", (10, 20.25, 30, 40))
    assert b"margin-left:9pt;left:10pt;top:20.25pt;width:30pt;height:40pt" in moved
    assert moved.startswith(vml[: vml.index(b'<v:shape id="_x0000_s1"')])
    assert move_vml_shape(vml, "7", (0, 0, 1, 1)) == vml
