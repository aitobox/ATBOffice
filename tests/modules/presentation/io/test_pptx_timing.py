# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Animations are saved in the timeline structure PowerPoint writes (#859)."""

from __future__ import annotations

from pathlib import Path

from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.io.pptx_writer import write_pptx
from atboffice.modules.presentation.io.writer_slide import slide_to_xml
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.shape import Fill, Shape
from atboffice.modules.presentation.models.slide import Animation, Slide
from atboffice.modules.presentation.models.text import Paragraph, TextBody, TextRun
from atboffice.vfs import etree as ET

OFFICE = Path(__file__).parents[3] / "fixtures" / "pptx_r3" / "office_animations.pptx"
P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"


def _text_box(sid: str, *lines: str, **kw) -> Shape:
    paragraphs = [Paragraph(runs=[TextRun(text=t)]) for t in lines or ("text",)]
    return Shape(id=sid, type="text", w=100, h=40, text=TextBody(paragraphs=paragraphs), **kw)


def _anim(n: int, sid: str = "a", start: str = "click", **kw) -> Animation:
    return Animation(id=f"n{n}", sid=sid, start=start, **{"eff": "fade", **kw})


def _timing(shapes: list[Shape], animations: list[Animation]) -> ET.ElementType:
    slide = Slide(id="s", shapes=shapes, animations=animations)
    root = ET.fromstring(slide_to_xml(slide).encode())
    ids = [el.get("id") for el in root.iter(f"{P}cTn")]
    assert len(ids) == len(set(ids))
    return root.find(f"{P}timing")


def _shape_of_tree(el: ET.ElementType) -> list:
    """The nested cTn's of a sequence as (node type, start delays, children)."""
    out = []
    for ctn in el.findall(f"{P}childTnLst/{P}par/{P}cTn"):
        conditions = ctn.findall(f"{P}stCondLst/{P}cond")
        delays = [c.get("delay") for c in conditions]
        out.append((ctn.get("nodeType"), delays, _shape_of_tree(ctn)))
    return out


def _main(timing: ET.ElementType) -> ET.ElementType:
    return next(el for el in timing.iter(f"{P}cTn") if el.get("nodeType") == "mainSeq")


def _conditions(timing: ET.ElementType) -> list[tuple[str, str]]:
    seq = _main(timing).getparent()
    return [
        (el.tag.removeprefix(P), el.find(f"{P}cond").get("evt"))
        for el in seq
        if el.tag != f"{P}cTn"
    ]


def test_the_timeline_is_the_one_powerpoint_writes() -> None:
    office = ET.fromstring(
        read_pptx(OFFICE).props["_source_package"].read_part("ppt/slides/slide1.xml")
    ).find(f"{P}timing")
    ours = _timing([_text_box("a")], [_anim(1), _anim(2, start="after", cls="emph", eff="spin")])
    assert _shape_of_tree(_main(ours)) == _shape_of_tree(_main(office))
    assert _conditions(ours) == _conditions(office)
    assert _conditions(ours) == [("prevCondLst", "onPrev"), ("nextCondLst", "onNext")]
    builds = [[(b.tag, b.get("grpId")) for b in t.find(f"{P}bldLst")] for t in (ours, office)]
    assert builds[0] == builds[1] == [(f"{P}bldP", "0"), (f"{P}bldP", "1")]


def test_an_effect_after_others_waits_for_the_longest() -> None:
    timing = _timing(
        [_text_box("a")],
        [
            _anim(1, dur=500),
            _anim(2, start="with", dur=800, delay=400),
            _anim(3, start="after", dur=300),
            _anim(4, start="after", eff="appear"),
            _anim(5, start="after"),
            _anim(6),
        ],
    )
    first, second = _shape_of_tree(_main(timing))
    assert [run[1] for run in first[2]] == [["0"], ["1200"], ["1500"], ["1500"]]
    assert [e[0] for e in first[2][0][2]] == ["clickEffect", "withEffect"]
    assert [run[1] for run in second[2]] == [["0"]]


def test_an_opening_effect_starts_with_the_slide() -> None:
    timing = _timing([_text_box("a")], [_anim(1, start="after")])
    group = _main(timing).find(f"{P}childTnLst/{P}par/{P}cTn")
    conditions = group.findall(f"{P}stCondLst/{P}cond")
    assert [(c.get("delay"), c.get("evt")) for c in conditions] == [
        ("indefinite", None),
        ("0", "onBegin"),
    ]
    assert conditions[1].find(f"{P}tn").get("val") == _main(timing).get("id")


def test_the_build_list_names_text_shapes_only() -> None:
    filled = _text_box("b", fill=Fill.solid("#FF0000"))
    group = Shape(id="g", type="group", w=10, h=10, kids=[_text_box("kid")])
    timing = _timing([_text_box("a"), filled, group], [_anim(1), _anim(2, "b"), _anim(3, "g")])
    builds = {b.get("spid"): b.get("animBg") for b in timing.find(f"{P}bldLst")}
    assert builds == {"2": None, "3": "1"}
    groups = [e.get("grpId") for e in timing.iter(f"{P}cTn") if e.get("presetID")]
    assert groups == ["0", "0", None]


def test_paragraph_effects_share_one_build() -> None:
    timing = _timing(
        [_text_box("a", "one", "two")],
        [_anim(1, para=0), _anim(2, para=1), _anim(3, para=0, cls="exit"), _anim(4, para=0)],
    )
    builds = [(b.get("grpId"), b.get("build")) for b in timing.find(f"{P}bldLst")]
    assert builds == [("0", "p"), ("1", "p"), ("2", "p")]
    ranges = timing.findall(f".//{P}spTgt/{P}txEl/{P}pRg")
    assert {(r.get("st"), r.get("end")) for r in ranges} == {("0", "0"), ("1", "1")}


def test_an_effect_on_a_deleted_shape_is_left_out() -> None:
    timing = _timing([_text_box("a")], [_anim(1, "gone"), _anim(2)])
    assert {t.get("spid") for t in timing.iter(f"{P}spTgt")} == {"2"}


def test_office_animations_are_read_with_their_lengths() -> None:
    pres = read_pptx(OFFICE)
    slide = pres.slides[0]
    expected = [("fade", "click", 500, 0), ("spin", "after", 2000, 0)]
    assert [(a.eff, a.start, a.dur, a.delay) for a in slide.animations] == expected
    slide.is_modified = True
    again = read_pptx(write_pptx(pres)).slides[0]
    assert [(a.eff, a.start, a.dur, a.delay) for a in again.animations] == expected


def test_paragraph_and_delay_survive_a_round_trip() -> None:
    pres = Presentation.create_new(title="Deck")
    slide = pres.slides[0]
    slide.shapes.append(_text_box("box", "one", "two"))
    slide.animations = [_anim(1, "box", para=1, delay=250), _anim(2, "box", start="with", dur=900)]
    again = read_pptx(write_pptx(pres)).slides[0].animations
    assert [(a.para, a.delay, a.dur, a.start) for a in again] == [
        (1, 250, 500, "click"),
        (None, 0, 900, "with"),
    ]
