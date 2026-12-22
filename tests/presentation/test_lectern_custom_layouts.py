# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Custom slide layouts: commands, slides on them and the pptx round trip (#812)."""

from __future__ import annotations

import io
import posixpath
import re
import zipfile

import pytest

from atboffice.modules.presentation.io.pptx_reader import PptxReader
from atboffice.modules.presentation.io.pptx_writer import write_pptx
from atboffice.modules.presentation.models.designs import DesignTemplate
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.shape import Fill, Shape
from atboffice.vfs import etree as ET
from atboffice.vfs.opc import SourcePackage
from tests.presentation.lectern_command_helpers import Lectern

P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
R_ID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
BOX = {"x": 100.0, "y": 150.0, "w": 300.0, "h": 200.0}


def load(data: bytes) -> Presentation:
    return PptxReader(SourcePackage.from_bytes(data)).read()


def the_design(pres: Presentation) -> DesignTemplate:
    return pres.get_design_for_slide(pres.slides[0])


def layout_part_of(data: bytes, slide_part: str) -> str:
    rels = SourcePackage.from_bytes(data).get_relationships(slide_part)
    return next(r.resolve_target(slide_part) for r in rels if r.type.endswith("/slideLayout"))


def check_package(data: bytes) -> None:
    """Every relationship resolves, and layout ids are unique and all have a part."""
    pkg = SourcePackage.from_bytes(data)
    names = zipfile.ZipFile(io.BytesIO(data)).namelist()
    assert len(names) == len(set(names))
    for part in pkg.parts():
        if part.endswith(".xml") and part.startswith("ppt/"):
            for rel in pkg.get_relationships(part):
                assert rel.is_external or pkg.has_part(rel.resolve_target(part)), (part, rel)
    ids: list[str] = []
    for master in [p for p in pkg.parts() if re.match(r"ppt/slideMasters/[^/]+\.xml$", p)]:
        root = ET.fromstring(pkg.read_part(master))
        entries = list(root.find(f"{P}sldLayoutIdLst"))
        rels = {r.id: r for r in pkg.get_relationships(master)}
        assert all(rels[e.get(R_ID)].type.endswith("/slideLayout") for e in entries)
        assert len(entries) == sum(r.type.endswith("/slideLayout") for r in rels.values())
        ids += [e.get("id") for e in entries]
    assert len(ids) == len(set(ids))
    for part in [p for p in pkg.parts() if p.startswith("ppt/slideLayouts/slideLayout")]:
        assert pkg.get_content_type(part).endswith("slideLayout+xml")
        root = ET.fromstring(pkg.read_part(part))
        assert [posixpath.basename(c.tag.split("}")[1]) for c in root][:2] == ["cSld", "clrMapOvr"]
        shape_ids = [e.get("id") for e in root.iter(f"{P}cNvPr")]
        assert len(shape_ids) == len(set(shape_ids)), part


@pytest.fixture
def deck() -> Lectern:
    return Lectern(slides=2)


def picture_layout(deck: Lectern, name: str = "Photo page") -> str:
    key = deck.ok("lectern.layout.add", name=name)["layout"]
    deck.ok("lectern.layout.add_placeholder", layout=key, type="pic", **BOX)
    return str(key)


def test_layout_and_placeholder_are_one_undo_step_each(deck: Lectern) -> None:
    key = picture_layout(deck)
    listed = deck.ok("lectern.layout.list")["custom"]
    assert [(c["layout"], c["name"]) for c in listed] == [(key, "Photo page")]
    assert [p["type"] for p in listed[0]["placeholders"]] == ["title", "pic"]
    assert listed[0]["placeholders"][1]["idx"] == 13
    assert deck.steps == 2
    deck.undo()
    assert [f["type"] for f in the_design(deck.pres).layouts[0].frames] == ["title"]
    deck.undo()
    assert the_design(deck.pres).layouts == []
    deck.redo()
    deck.redo()
    assert len(the_design(deck.pres).layouts[0].frames) == 2


def test_unnamed_layouts_get_different_names_and_boxes(deck: Lectern) -> None:
    first = deck.ok("lectern.layout.add")
    second = deck.ok("lectern.layout.add")
    assert first["name"] != second["name"]
    boxes = [
        deck.ok("lectern.layout.add_placeholder", layout=first["layout"])["placeholder"]
        for _ in range(2)
    ]
    assert (boxes[0]["x"], boxes[0]["idx"]) != (boxes[1]["x"], boxes[1]["idx"])


def test_bad_parameters_change_nothing(deck: Lectern) -> None:
    key = deck.ok("lectern.layout.add")["layout"]
    steps = deck.steps
    for name, params in (
        ("lectern.layout.add", {"design_id": "nope"}),
        ("lectern.layout.add_placeholder", {"layout": "custom:nope"}),
        ("lectern.layout.add_placeholder", {"layout": key, "type": "title"}),
        ("lectern.layout.add_placeholder", {"layout": key, "type": "pic", "vertical": True}),
        ("lectern.layout.add_placeholder", {"layout": key, "w": 0.0}),
        ("lectern.layout.rename", {"layout": key, "name": "  "}),
        ("lectern.slide.set_layout", {"layout": "custom:nope"}),
        ("lectern.slide.add", {"layout": "custom:nope"}),
    ):
        assert deck.error(name, **params) == "invalid_params", name
    assert deck.steps == steps


def test_slides_use_a_custom_layout(deck: Lectern) -> None:
    key = picture_layout(deck)
    index = deck.ok("lectern.slide.add", layout=key)["slide"]
    pic = deck.pres.slides[index].shapes[1]
    assert (pic.placeholder.type, pic.placeholder.idx) == ("pic", 13)
    assert (pic.x, pic.y, pic.w, pic.h) == (100.0, 150.0, 300.0, 200.0)
    deck.ok("lectern.slide.set_layout", layout=key, slides=[1])
    assert deck.pres.slides[1].layout == key
    # A used layout cannot be deleted; an unused one can.
    assert deck.error("lectern.layout.delete", layout=key) == "invalid_params"
    deck.ok("lectern.slide.set_layout", layout="text", slides=[0, 1, 2])
    deck.ok("lectern.layout.delete", layout=key)
    assert the_design(deck.pres).layouts == []


def test_slides_follow_a_moved_placeholder_unless_moved_themselves(deck: Lectern) -> None:
    key = picture_layout(deck)
    for _ in range(2):
        deck.ok("lectern.slide.add", layout=key)
    follows, moved = [s for s in deck.pres.slides if s.layout == key]
    moved.shapes[1].x = 7.0
    design = the_design(deck.pres)
    layout = design.custom_layout(key)
    assert layout is not None
    frames = [dict(f) for f in layout.frames]
    frames[1]["x"] = 222.0
    deck.pres.update_layout(design, layout, frames)
    assert (follows.shapes[1].x, moved.shapes[1].x) == (222.0, 7.0)


def test_graphics_and_background_come_and_go_with_the_layout(deck: Lectern) -> None:
    key = picture_layout(deck)
    layout = the_design(deck.pres).custom_layout(key)
    assert layout is not None
    layout.shapes.append(Shape(id="logo", type="shape", name="Logo", geom="rect", w=20, h=20))
    layout.bg = Fill.solid("#112233")
    slide = deck.pres.slides[1]
    deck.pres.apply_layout(slide, key)
    assert [s.name for s in slide.layout_decos] == ["Logo"]
    assert slide.bg == Fill.solid("#112233")
    deck.pres.apply_layout(slide, "text")
    assert slide.layout_decos == [] and slide.bg is None
    slide.bg = Fill.solid("#445566")  # the slide's own background is kept
    deck.pres.apply_layout(slide, key)
    assert slide.bg == Fill.solid("#445566")


def test_design_and_size_changes_keep_custom_layouts(deck: Lectern) -> None:
    key = picture_layout(deck)
    deck.ok("lectern.slide.set_layout", layout=key, slides=[0])
    deck.pres.change_size(deck.pres.w / 2, deck.pres.h)
    assert deck.pres.slides[0].shapes[1].x == pytest.approx(50.0)
    deck.pres.apply_design("default")
    slide = deck.pres.slides[0]
    layout = deck.pres.get_design_for_slide(slide).custom_layout(slide.layout)
    assert layout is not None and layout.name == "Photo page"
    assert DesignTemplate.from_dict(the_design(deck.pres).to_dict()).layouts == [layout]


def test_a_new_deck_saves_and_reloads_its_layouts(deck: Lectern) -> None:
    key = picture_layout(deck, "Photo & <page>")
    deck.ok("lectern.layout.add_placeholder", layout=key, type="body", vertical=True)
    deck.ok("lectern.slide.set_layout", layout=key, slides=[1])
    data = write_pptx(deck.pres)
    check_package(data)
    assert layout_part_of(data, "ppt/slides/slide2.xml") == "ppt/slideLayouts/slideLayout4.xml"
    assert layout_part_of(data, "ppt/slides/slide1.xml") == "ppt/slideLayouts/slideLayout1.xml"
    again = load(data)
    (layout,) = the_design(again).layouts
    assert layout.name == "Photo & <page>"
    assert [(f["type"], f["idx"]) for f in layout.frames] == [
        ("title", 0),
        ("pic", 13),
        ("body", 14),
    ]
    assert layout.frames[1] == {"type": "pic", "idx": 13, **BOX}
    assert layout.frames[2]["vert"] == "eaVert"
    assert again.slides[1].layout == layout.key


def saved_deck() -> bytes:
    deck = Lectern(slides=3)
    key = picture_layout(deck)
    deck.ok("lectern.slide.set_layout", layout=key, slides=[1])
    return write_pptx(deck.pres)


def test_an_untouched_deck_keeps_every_layout_byte() -> None:
    data = saved_deck()
    before, after = SourcePackage.from_bytes(data), SourcePackage.from_bytes(write_pptx(load(data)))
    for part in before.parts():
        if part.startswith(("ppt/slideLayouts/", "ppt/slideMasters/", "ppt/slides/")):
            assert after.read_part(part) == before.read_part(part), part


def test_a_loaded_layout_is_patched_in_place() -> None:
    data = saved_deck()
    part = "ppt/slideLayouts/slideLayout4.xml"
    # Markup Lectern does not model, as PowerPoint writes it
    source = SourcePackage.from_bytes(data)
    xml = source.read_part(part).replace(
        b"<a:lstStyle/>", b'<a:lstStyle><a:lvl1pPr marL="77"/></a:lstStyle>', 1
    )
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as src, zipfile.ZipFile(out, "w") as dst:
        for name in src.namelist():
            dst.writestr(name, xml if name == part else src.read(name))

    deck = Lectern(load(out.getvalue()))
    design = the_design(deck.pres)
    (layout,) = design.layouts
    deck.ok("lectern.layout.rename", layout=layout.key, name="Renamed")
    deck.ok("lectern.layout.add_placeholder", layout=layout.key, type="chart", **BOX)
    (layout,) = the_design(deck.pres).layouts
    frames = [dict(f) for f in layout.frames]
    frames[1]["x"] = 33.0
    deck.pres.update_layout(the_design(deck.pres), layout, frames)
    layout.shapes.append(Shape(id="logo", type="shape", name="Logo", geom="rect", w=20, h=20))
    data = write_pptx(deck.pres)
    check_package(data)
    assert b'marL="77"' in SourcePackage.from_bytes(data).read_part(part)
    (layout,) = the_design(load(data)).layouts
    assert layout.name == "Renamed"
    assert [(f["type"], f["idx"], f["x"]) for f in layout.frames][1:] == [
        ("pic", 13, 33.0),
        ("chart", 14, 100.0),
    ]
    assert [s.name for s in layout.decorations] == ["Logo"]


def test_adding_and_deleting_layouts_in_a_loaded_deck() -> None:
    deck = Lectern(load(saved_deck()))
    old = the_design(deck.pres).layouts[0].key
    new = picture_layout(deck, "Second")
    deck.ok("lectern.slide.set_layout", layout=new, slides=[2])
    deck.ok("lectern.slide.add", layout=new, index=3)
    deck.ok("lectern.slide.set_layout", layout="blank", slides=[1])
    deck.ok("lectern.layout.delete", layout=old)
    first = write_pptx(deck.pres)
    names = [zipfile.ZipFile(io.BytesIO(d)).namelist() for d in (first, write_pptx(deck.pres))]
    assert names[0] == names[1]  # saving again adds nothing
    check_package(first)
    pkg = SourcePackage.from_bytes(first)
    assert not pkg.has_part("ppt/slideLayouts/slideLayout4.xml")
    again = load(first)
    assert [c.name for c in the_design(again).layouts] == ["Second"]
    assert sum(s.layout == the_design(again).layouts[0].key for s in again.slides) == 2
    # The slide that left the deleted layout moved to the master's own Blank layout.
    assert "blank" in [s.layout for s in again.slides]


def test_a_strict_deck_stays_strict() -> None:
    out = io.BytesIO()
    transitional = b"http://schemas.openxmlformats.org/%s/2006/%s"
    strict = b"http://purl.oclc.org/ooxml/%s/%s"
    kinds = [(b"presentationml", b"main"), (b"drawingml", b"main")]
    kinds.append((b"officeDocument", b"relationships"))
    with zipfile.ZipFile(io.BytesIO(saved_deck())) as src, zipfile.ZipFile(out, "w") as dst:
        for name in src.namelist():
            data = src.read(name)
            for kind in kinds:
                data = data.replace(transitional % kind, strict % kind)
            dst.writestr(name, data)
    deck = Lectern(load(out.getvalue()))
    (layout,) = the_design(deck.pres).layouts
    deck.ok("lectern.layout.add_placeholder", layout=layout.key, type="chart", **BOX)
    picture_layout(deck, "Second")
    data = write_pptx(deck.pres)
    pkg = SourcePackage.from_bytes(data)
    for part in ("ppt/slideMasters/slideMaster1.xml", "ppt/slideLayouts/slideLayout4.xml"):
        xml = pkg.read_part(part)
        assert b"purl.oclc.org/ooxml/presentationml/main" in xml
        assert b"schemas.openxmlformats.org/presentationml" not in xml
    layouts = the_design(load(data)).layouts
    assert [(c.name, len(c.frames)) for c in layouts] == [("Photo page", 3), ("Second", 2)]
