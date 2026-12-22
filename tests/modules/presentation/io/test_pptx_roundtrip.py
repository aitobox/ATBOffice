# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Slide XML that PowerPoint has to be able to reopen: timing nodes and outlines."""

from __future__ import annotations

import io
import zipfile

import pytest

from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.io.pptx_writer import write_pptx
from atboffice.modules.presentation.io.writer_slide import timing_to_xml
from atboffice.modules.presentation.io.xml_utils import NS_A, NS_P, line_to_xml
from atboffice.modules.presentation.models.media_item import MediaItem, PlaybackSettings
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.shape import Line, PlaceholderInfo, Shape
from atboffice.modules.presentation.models.slide import Animation, Slide
from atboffice.modules.presentation.models.text import TextBody
from atboffice.vfs import etree as ET

P = f"{{{NS_P}}}"
A = f"{{{NS_A}}}"


def _timing(slide: Slide, ids: dict[str, str]) -> ET.Element | None:
    xml = timing_to_xml(slide, ids)
    if not xml:
        return None
    return ET.fromstring(xml.replace("<p:timing", f'<p:timing xmlns:p="{NS_P}"', 1))


def _media_shape(sid: str, media_type: str, **playback) -> Shape:
    return Shape(
        id=sid,
        type="image",
        media_item=MediaItem(
            media_type=media_type,
            media_path=f"ppt/media/{sid}.bin",
            playback=PlaybackSettings(**playback),
        ),
    )


def _slide_root(data: bytes, name: str = "ppt/slides/slide1.xml") -> ET.Element:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return ET.fromstring(zf.read(name))


def test_plain_image_writes_no_timing() -> None:
    slide = Slide(id="s1", shapes=[_media_shape("pic", "image")])
    assert _timing(slide, {"pic": "4"}) is None


@pytest.mark.parametrize("media_type", ["audio", "video"])
def test_media_node_is_wrapped_beside_the_main_sequence(media_type: str) -> None:
    slide = Slide(id="s1", shapes=[_media_shape("m", media_type), _media_shape("pic", "image")])
    root = _timing(slide, {"m": "5", "pic": "6"})
    assert root is not None
    nodes = list(root.iter(f"{P}cMediaNode"))
    assert len(nodes) == 1
    wrapper = root.find(f"{P}tnLst/{P}par/{P}cTn/{P}childTnLst/{P}{media_type}")
    assert wrapper is not None
    assert list(wrapper) == nodes
    assert nodes[0].find(f"{P}tgtEl/{P}spTgt").get("spid") == "5"
    # An empty main sequence has no children, which the schema does not allow.
    assert root.find(f".//{P}seq") is None


def test_media_and_animation_share_one_timeline() -> None:
    slide = Slide(
        id="s1",
        shapes=[_media_shape("m", "video"), Shape(id="box")],
        animations=[Animation(id="a1", sid="box", cls="entr", eff="fade", start="click")],
    )
    root = _timing(slide, {"m": "5", "box": "6"})
    children = root.find(f"{P}tnLst/{P}par/{P}cTn/{P}childTnLst")
    assert [c.tag for c in children] == [f"{P}seq", f"{P}video"]
    ids = [c.get("id") for c in root.iter(f"{P}cTn")]
    assert len(ids) == len(set(ids))


@pytest.mark.parametrize(("auto_play", "delay"), [(False, "indefinite"), (True, "0")])
def test_media_starts_as_its_playback_says(auto_play: bool, delay: str) -> None:
    slide = Slide(id="s1", shapes=[_media_shape("m", "video", auto_play=auto_play)])
    root = _timing(slide, {"m": "5"})
    assert root.find(f".//{P}cMediaNode/{P}cTn/{P}stCondLst/{P}cond").get("delay") == delay


def test_kept_timing_follows_renumbered_shapes() -> None:
    raw = (
        f'<p:timing xmlns:p="{NS_P}"><p:tnLst/>'
        '<p:bldLst><p:bldP spid="37" grpId="0"/></p:bldLst></p:timing>'
    )
    slide = Slide(id="s1", shapes=[_media_shape("37", "image")], raw_timing_xml=raw)
    root = ET.fromstring(timing_to_xml(slide, {"37": "2"}))
    assert root.find(f".//{P}bldP").get("spid") == "2"

    gone = ET.fromstring(
        timing_to_xml(slide, {}).replace("<p:timing", f'<p:timing xmlns:p="{NS_P}"', 1)
    )
    assert gone.find(f".//{P}bldP") is None


def test_no_line_is_written_as_no_fill() -> None:
    assert line_to_xml(Line.none()) == "<a:ln><a:noFill/></a:ln>"
    assert "solidFill" in line_to_xml(Line(color="#FF0000", width=1.0))


def _placeholder_deck() -> bytes:
    pres = Presentation()
    pres.slides.append(
        Slide(
            id="s1",
            layout="text",
            shapes=[
                Shape(
                    id="t",
                    type="text",
                    name="Title 1",
                    x=40,
                    y=30,
                    w=600,
                    h=80,
                    line=Line.none(),
                    placeholder=PlaceholderInfo(type="title"),
                    text=TextBody.from_plain_text("Hello"),
                )
            ],
        )
    )
    return write_pptx(pres)


def _strip_line(data: bytes) -> bytes:
    """The deck as PowerPoint writes it: the slide's placeholder has no ``a:ln``."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as src, zipfile.ZipFile(out, "w") as dst:
        for name in src.namelist():
            body = src.read(name)
            if name == "ppt/slides/slide1.xml":
                body = body.replace(b"<a:ln><a:noFill/></a:ln>", b"").replace(
                    b"<a:ln><a:noFill /></a:ln>", b""
                )
            dst.writestr(name, body)
    return out.getvalue()


def test_untouched_placeholder_gains_no_outline() -> None:
    pres = read_pptx(_strip_line(_placeholder_deck()))
    title = pres.slides[0].shapes[0]
    assert title.line.type == "none"
    title.x += 10
    saved = write_pptx(pres)
    sp_pr = _slide_root(saved).find(f".//{P}sp/{P}spPr")
    assert sp_pr.find(f"{A}ln") is None


def test_outline_set_on_a_placeholder_is_saved() -> None:
    pres = read_pptx(_strip_line(_placeholder_deck()))
    pres.slides[0].shapes[0].line = Line(color="#FF0000", width=2.0)
    root = _slide_root(write_pptx(pres))
    ln = root.find(f".//{P}sp/{P}spPr/{A}ln")
    assert ln.get("w") == "25400"
    assert ln.find(f"{A}solidFill/{A}srgbClr").get("val") == "FF0000"
