# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""PPTX writer keeps backgrounds, links, alt text, numbering and timing (issue #501)."""

from __future__ import annotations

import io
import zipfile

from atboffice.modules.presentation.io import read_pptx, write_pptx
from atboffice.modules.presentation.io.writer_templates import CLR_MAP
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.shape import Fill, Shape
from atboffice.modules.presentation.models.slide import Animation, Slide
from atboffice.modules.presentation.models.text import Paragraph, TextBody, TextRun
from atboffice.vfs import etree as ET


def _pres(*slides: Slide) -> Presentation:
    pres = Presentation.create_new(title="t", empty=True)
    pres.slides.extend(slides)
    return pres


def _slide_xml(data: bytes, n: int = 1) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return zf.read(f"ppt/slides/slide{n}.xml").decode()


def _text_shape(sid: str, runs: list[TextRun], bullet: dict | None = None) -> Shape:
    para = Paragraph(runs=runs, props={"bu": bullet} if bullet else {})
    return Shape(id=sid, type="text", x=10, y=10, w=200, h=50, text=TextBody(paragraphs=[para]))


def test_slide_background_and_hide_master_round_trip() -> None:
    slide = Slide(id="s1", layout="blank", bg=Fill.solid("#112233"), hide_master=True)
    out = write_pptx(_pres(slide))
    xml = _slide_xml(out)
    assert 'showMasterSp="0"' in xml and "<p:bg>" in xml
    again = read_pptx(out).slides[0]
    assert again.hide_master is True
    assert again.bg is not None and again.bg.color.upper().lstrip("#") == "112233"


def test_inherited_background_is_not_baked_into_slide() -> None:
    src = write_pptx(_pres(Slide(id="s1", layout="blank")))
    pres = read_pptx(src)
    pres.slides[0].add_shape(Shape(id="x", type="rect", x=1, y=1, w=5, h=5))
    assert "<p:bg>" not in _slide_xml(write_pptx(pres))


def test_shape_hyperlink_actions_and_alt_text_round_trip() -> None:
    s1 = Slide(id="s1", layout="blank")
    s2 = Slide(id="s2", layout="blank")
    s1.add_shape(
        Shape(
            id="a",
            type="rect",
            x=0,
            y=0,
            w=10,
            h=10,
            alt="Company logo",
            link={"url": "https://example.com/", "kind": "external", "tooltip": "Home"},
        )
    )
    s1.add_shape(
        Shape(
            id="b",
            type="rect",
            x=20,
            y=0,
            w=10,
            h=10,
            link={
                "actions": {
                    "click": {"none": False, "action": "slide", "slide": "s2"},
                    "hover": {"none": False, "action": "next"},
                }
            },
        )
    )
    out = write_pptx(_pres(s1, s2))
    xml = _slide_xml(out)
    assert 'descr="Company logo"' in xml
    assert "ppaction://hlinksldjump" in xml and "jump=nextslide" in xml
    ET.fromstring(xml.encode())  # well-formed

    again = read_pptx(out)
    shapes = {sh.name: sh for sh in again.slides[0].shapes}
    a, b = list(again.slides[0].shapes)
    assert a.alt == "Company logo"
    assert a.link == {"url": "https://example.com/", "kind": "external", "tooltip": "Home"}
    assert b.link["actions"]["click"]["slide"] == again.slides[1].id
    assert b.link["actions"]["hover"]["action"] == "next"
    assert shapes


def test_run_hyperlink_and_numbered_list_round_trip() -> None:
    shape = _text_shape("t", [TextRun(text="site", link="https://atb.example/")], {"t": "num"})
    slide = Slide(id="s1", layout="blank")
    slide.add_shape(shape)
    out = write_pptx(_pres(slide))
    xml = _slide_xml(out)
    assert "<a:buAutoNum" in xml and "<a:hlinkClick" in xml
    para = read_pptx(out).slides[0].shapes[0].text.paragraphs[0]
    bu = para.props.get("bu")
    bu_type = bu.get("t") if isinstance(bu, dict) else getattr(bu, "type", None)
    assert bu_type in ("auto", "num")
    assert para.runs[0].link == "https://atb.example/"


def test_connector_ids_are_numeric_and_timing_has_par_wrappers() -> None:
    slide = Slide(id="s1", layout="blank")
    slide.add_shape(Shape(id="uuid-a", type="rect", x=0, y=0, w=10, h=10))
    slide.add_shape(Shape(id="uuid-b", type="rect", x=50, y=0, w=10, h=10))
    slide.add_shape(
        Shape(
            id="c",
            type="line",
            geom="straightConnector1",
            x=10,
            y=5,
            w=40,
            h=0,
            cxn_start={"id": "uuid-a", "idx": 3},
            cxn_end={"id": "uuid-b", "idx": 1},
        )
    )
    slide.animations = [
        Animation(id="1", sid="uuid-a", cls="entr", eff="fade", start="click", dur=700),
        Animation(
            id="2", sid="uuid-b", cls="path", eff="custom", start="with", pts=[[0, 0], [0.5, 0.25]]
        ),
    ]
    out = write_pptx(_pres(slide))
    root = ET.fromstring(_slide_xml(out).encode())
    a_ns = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
    p_ns = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
    st = root.find(f".//{a_ns}stCxn")
    assert st is not None and st.get("id", "").isdigit()
    main_seq = next(c for c in root.iter(f"{p_ns}cTn") if c.get("nodeType") == "mainSeq")
    kids = main_seq.find(f"{p_ns}childTnLst")
    assert kids is not None and all(k.tag == f"{p_ns}par" for k in kids)
    assert root.find(f".//{p_ns}animMotion") is not None

    anims = read_pptx(out).slides[0].animations
    assert [a.cls for a in anims] == ["entr", "path"]
    assert anims[0].dur == 700
    assert anims[1].pts == [[0.0, 0.0], [0.5, 0.25]]


def test_clr_map_accent5_is_not_mapped_to_accent6() -> None:
    assert 'accent5="accent5"' in CLR_MAP
