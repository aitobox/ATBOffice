# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1164: a slide keeps the colour mapping it puts over the master's."""

from __future__ import annotations

import io

from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.io.writer_slide import slide_to_xml
from atboffice.modules.presentation.models.slide import Slide, dup_slide
from atboffice.vfs import etree as ET
from tests.presentation.pptx_r9_helpers import (
    NS,
    add_textbox,
    edited,
    fixture,
    load,
    part,
    save,
    with_parts,
)

DECK = "chart_pt_color_bg1"
MASTER_MAPPING = b"<a:masterClrMapping/>"
SLOTS = {"dk1", "lt1", "dk2", "lt2", "hlink", "folHlink", *(f"accent{n}" for n in range(1, 7))}


def _override(root: ET.Element) -> dict[str, str] | None:
    found = root.find("p:clrMapOvr/a:overrideClrMapping", NS)
    return dict(found.attrib) if found is not None else None


def test_the_override_is_saved_as_it_was() -> None:
    before, after, data = edited(DECK)
    assert _override(before)["bg1"] == "dk1"
    assert _override(after) == _override(before)
    assert after.find("p:clrMapOvr/a:masterClrMapping", NS) is None
    assert read_pptx(io.BytesIO(data)).slides[0].clr_map_ovr == _override(before)


def test_a_slide_without_one_follows_the_master() -> None:
    _before, after, _data = edited("bulletColor")
    assert after.find("p:clrMapOvr/a:masterClrMapping", NS) is not None
    assert _override(after) is None


def test_a_partial_override_is_completed_and_a_bad_slot_is_not_written() -> None:
    design = next(iter(load(DECK).designs.values()))
    design.clr_map = {"bg1": "lt1", "tx1": "dk1", "bg2": "dk2"}
    slide = Slide(id="s", clr_map_ovr={"bg1": "dk1", "tx1": "nonsense"})
    found = _override(ET.fromstring(slide_to_xml(slide, design).encode()))
    assert len(found) == 12 and set(found.values()) <= SLOTS
    assert (found["bg1"], found["tx1"], found["bg2"]) == ("dk1", "dk1", "dk2")


def _layout_override_deck() -> bytes:
    """The deck with the slide's override moved to its layout."""
    source = fixture(DECK)
    mapping = ET.tostring(part(source).find("p:clrMapOvr/a:overrideClrMapping", NS))
    rels = part(source, "ppt/slides/_rels/slide1.xml.rels")
    target = next(r.get("Target") for r in rels if r.get("Type").endswith("/slideLayout"))
    layout = target.replace("..", "ppt")

    def slide(xml: bytes) -> bytes:
        start = xml.index(b"<a:overrideClrMapping")
        return xml[:start] + MASTER_MAPPING + xml[xml.index(b"/>", start) + 2 :]

    return with_parts(
        source,
        {
            "ppt/slides/slide1.xml": slide,
            layout: lambda xml: xml.replace(MASTER_MAPPING, mapping),
        },
    )


def test_the_override_of_the_layout_stays_with_the_layout() -> None:
    pres = read_pptx(io.BytesIO(_layout_override_deck()))
    assert pres.slides[0].clr_map_ovr["bg1"] == "dk1"
    add_textbox(pres)
    assert _override(part(save(pres))) is None


def test_a_duplicate_keeps_the_mapping() -> None:
    pres = load(DECK)
    pres.slides.append(dup_slide(pres.slides[0]))
    assert _override(part(save(pres), "ppt/slides/slide2.xml"))["bg1"] == "dk1"
