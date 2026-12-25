# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#973: embedded and linked files (OLE objects) stay in the deck when a slide is edited."""

from __future__ import annotations

import io
import re
import zipfile
from collections.abc import Iterable
from pathlib import Path

import pytest

from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.io.pptx_writer import write_pptx
from atboffice.modules.presentation.io.source_objects import vml_picture_rid
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.shape import Line, Shape
from atboffice.modules.presentation.models.slide import dup_slide
from atboffice.modules.presentation.models.text import TextBody
from atboffice.vfs import etree as ET

CRAFT = Path(__file__).parents[2] / "docs" / "powerpoint" / "craft"
LINKED = CRAFT / "libreoffice__12b5c8257d02__ole-emf_min.pptx"  # mc:AlternateContent
EMBEDDED = CRAFT / "libreoffice__52988001bcd8__embedded.pptx"  # VML only
SLIDE = "ppt/slides/slide1.xml"
RELS = "ppt/slides/_rels/slide1.xml.rels"
VML = "ppt/drawings/vmlDrawing1.vml"
NS = {
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "mc": "http://schemas.openxmlformats.org/markup-compatibility/2006",
}
BOTH = pytest.mark.parametrize("fixture", [LINKED, EMBEDDED], ids=["alternate", "vml"])


def _parts(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        assert len(zf.namelist()) == len(set(zf.namelist()))
        return {name: zf.read(name) for name in zf.namelist()}


def _files(names: Iterable[str]) -> set[str]:
    return {name for name in names if name.startswith(("ppt/embeddings/", "ppt/media/"))}


def _repack(source: Path, **changes: bytes | None) -> bytes:
    """``source`` with other content for the parts ``slide``, ``rels`` and ``vml``."""
    names = {"slide": SLIDE, "rels": RELS, "vml": VML}
    parts = _parts(source.read_bytes())
    for key, data in changes.items():
        if data is None:
            del parts[names[key]]
        else:
            parts[names[key]] = data
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zf:
        for name, data in parts.items():
            zf.writestr(name, data)
    return out.getvalue()


def _frames(data: bytes, name: str = SLIDE) -> list[ET.Element]:
    return ET.fromstring(_parts(data)[name]).findall(".//p:graphicFrame", NS)


def _normal(frame: ET.Element) -> bytes:
    """The frame without its shape id, which is given out anew."""
    frame = ET.fromstring(ET.tostring(frame, with_tail=False))
    frame.find("p:nvGraphicFramePr/p:cNvPr", NS).set("id", "")
    return bytes(ET.tostring(frame, method="c14n", exclusive=True))


def _edit(pres: Presentation) -> None:
    shape = Shape(id="new_box", type="text", x=10, y=10, text=TextBody.from_text("Unrelated"))
    pres.slides[0].shapes.append(shape)


def _object(pres: Presentation) -> Shape:
    return next(s for s in pres.slides[0].shapes if s.source_object is not None)


@BOTH
def test_ole_frame_survives_unrelated_edits(fixture: Path) -> None:
    source = data = fixture.read_bytes()
    before = _parts(source)
    for _round in range(3):
        pres = read_pptx(data)
        _edit(pres)
        data = write_pptx(pres)
        after = _parts(data)
        assert [_normal(f) for f in _frames(data)] == [_normal(f) for f in _frames(source)]
        assert set(after) == set(before)
        for name in before:
            if name.startswith(("ppt/embeddings/", "ppt/media/", "ppt/drawings/")):
                assert after[name] == before[name]
        assert after[RELS].count(b"<Relationship ") == before[RELS].count(b"<Relationship ")


@BOTH
def test_ole_object_shows_its_preview(fixture: Path) -> None:
    pres = read_pptx(fixture.read_bytes())
    shape = _object(pres)
    assert (shape.type, shape.media) == ("image", "ppt/media/image1.emf")
    assert pres.props["_media_map"][shape.media] == _parts(fixture.read_bytes())[shape.media]
    assert shape.ole is not None
    assert bool(shape.ole.get("link")) == (fixture is LINKED)


@BOTH
def test_ole_object_takes_place_name_and_text_along(fixture: Path) -> None:
    pres = read_pptx(fixture.read_bytes())
    shape = _object(pres)
    shape.x, shape.y, shape.w, shape.h = 20.0, 30.0, 200.0, 100.0
    shape.name, shape.alt, shape.hidden = "Budget", "The <budget>", True
    data = write_pptx(pres)
    (frame,) = _frames(data)
    props = frame.find("p:nvGraphicFramePr/p:cNvPr", NS)
    assert (props.get("name"), props.get("descr"), props.get("hidden")) == (
        "Budget",
        "The <budget>",
        "1",
    )
    assert dict(frame.find("p:xfrm/a:off", NS).attrib) == {"x": "254000", "y": "381000"}
    assert dict(frame.find("p:xfrm/a:ext", NS).attrib) == {"cx": "2540000", "cy": "1270000"}
    if fixture is LINKED:
        assert frame.find(".//mc:Fallback//p:pic/p:spPr/a:xfrm/a:off", NS).get("x") == "254000"
    assert re.search(rb"left:20pt;\s*top:30pt;\s*width:200pt;\s*height:100pt", _parts(data)[VML])
    again = _object(read_pptx(data))
    assert (again.x, again.y, again.w, again.h) == (20.0, 30.0, 200.0, 100.0)


@BOTH
def test_ole_object_copies_and_changed_objects_keep_their_file(fixture: Path) -> None:
    pres = read_pptx(fixture.read_bytes())
    pres.slides.append(dup_slide(pres.slides[0]))
    data = write_pptx(pres)
    (copied,) = _frames(data, "ppt/slides/slide2.xml")
    assert copied.find(".//p:oleObj/p:pic", NS) is not None
    assert _normal(_frames(data)[0]) == _normal(_frames(fixture.read_bytes())[0])
    assert _files(_parts(data)) == _files(_parts(fixture.read_bytes()))

    pres = read_pptx(fixture.read_bytes())
    _object(pres).line = Line(color="#FF0000", width=2.0)
    (changed,) = _frames(write_pptx(pres))
    assert changed.find(".//p:oleObj/p:pic/p:spPr/a:ln", NS) is not None


def test_two_ole_objects_from_one_frame_do_not_share_the_vml_shape() -> None:
    pres = read_pptx(EMBEDDED.read_bytes())
    shape = _object(pres)
    twin = Shape.from_dict({**shape.to_dict(), "id": "twin"})
    twin.source_object = shape.source_object
    pres.slides[0].shapes.append(twin)
    frames = _frames(write_pptx(pres))
    assert [f.find(".//p:oleObj", NS).get("spid") for f in frames] == ["_x0000_s1026", None]


def test_deleted_ole_object_is_gone() -> None:
    pres = read_pptx(EMBEDDED.read_bytes())
    pres.slides[0].shapes.remove(_object(pres))
    assert _frames(write_pptx(pres)) == []


def test_ole_object_without_any_picture_gets_a_stand_in(qapp) -> None:  # noqa: ANN001
    data = _repack(EMBEDDED, vml=b"<xml/>")
    pres = read_pptx(data)
    shape = _object(pres)
    assert shape.media is not None and shape.media.startswith("object_")
    assert pres.props["_media_map"][shape.media].startswith(b"\x89PNG")
    _edit(pres)
    saved = write_pptx(pres)
    assert _normal(_frames(saved)[0]) == _normal(_frames(data)[0])
    assert set(_parts(saved)) == set(_parts(data))  # the stand-in is not saved


def test_ole_object_in_a_scaled_group() -> None:
    slide = _parts(LINKED.read_bytes())[SLIDE].decode()
    head = (
        '<p:grpSp><p:nvGrpSpPr><p:cNvPr id="20" name="G"/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
        '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="4572000" cy="3429000"/>'
        '<a:chOff x="0" y="0"/><a:chExt cx="9144000" cy="6858000"/></a:xfrm></p:grpSpPr>'
    )
    slide = slide.replace("<p:graphicFrame>", head + "<p:graphicFrame>")
    slide = slide.replace("</p:graphicFrame>", "</p:graphicFrame></p:grpSp>")
    pres = read_pptx(_repack(LINKED, slide=slide.encode()))
    kid = pres.slides[0].shapes[0].kids[0]
    x, w = kid.x, kid.w
    _edit(pres)
    data = write_pptx(pres)
    assert _frames(data)[0].find(".//mc:AlternateContent", NS) is not None
    assert _parts(data)[VML] == _parts(LINKED.read_bytes())[VML]  # nobody moved it
    again = read_pptx(data).slides[0].shapes[0].kids[0]
    assert (again.x, again.w) == pytest.approx((x, w), abs=0.02)


def test_ole_object_with_a_lost_file_is_left_as_it_was() -> None:
    rels = re.sub(
        rb'<Relationship Id="rId3"[^>]*/>', b"", _parts(EMBEDDED.read_bytes())[RELS], count=1
    )
    data = _repack(EMBEDDED, rels=rels)
    pres = read_pptx(data)
    assert _object(pres).ole is None
    _edit(pres)
    assert _normal(_frames(write_pptx(pres))[0]) == _normal(_frames(data)[0])


def test_kept_ole_frame_declares_the_prefix_it_requires() -> None:
    pres = read_pptx(LINKED.read_bytes())
    _edit(pres)
    choice = _frames(write_pptx(pres))[0].find(".//mc:Choice", NS)
    assert choice.nsmap[choice.get("Requires")] == "urn:schemas-microsoft-com:vml"


def test_ole_vml_picture_lookup() -> None:
    vml = _parts(EMBEDDED.read_bytes())[VML]
    assert vml_picture_rid(vml, "_x0000_s1026") == "rId1"
    assert vml_picture_rid(vml, "_x0000_s102") == ""
    assert vml_picture_rid(vml, "") == ""


def test_chart_preview_is_not_covered_by_its_border(qapp) -> None:  # noqa: ANN001
    """The border is a ring of lines and curves in one path; it was filled solid."""
    from atboffice.vfs.metafile import render_metafile_to_image

    image = render_metafile_to_image(_parts(LINKED.read_bytes())["ppt/media/image1.emf"])
    assert image is not None
    w, h = image.width(), image.height()
    assert image.pixelColor(w // 10, h // 2).name() == "#ffffff"
    assert image.pixelColor(w * 3 // 10, h // 2).name() == "#9bbb59"
