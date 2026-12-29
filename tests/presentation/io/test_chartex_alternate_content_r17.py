# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1250: a chart of Office 2016 (ChartEx) stays a chart when its slide is saved."""

from __future__ import annotations

import copy
import io
import posixpath
import zipfile

import pytest

from atboffice.modules.presentation.io.alternate_content import NS_MC, REL_CHART_EX
from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.shape import Shape
from atboffice.vfs import etree as ET
from tests.presentation.pptx_r9_helpers import (
    NS,
    SLIDE,
    add_textbox,
    edited,
    fixture,
    load,
    names,
    part,
    save,
    with_parts,
)

DECK = "Of16-02"
RELS = "ppt/slides/_rels/slide1.xml.rels"
_CHART = ".//{http://schemas.microsoft.com/office/drawing/2014/chartex}chart"
_RID = f"{{{NS['r']}}}id"


def _slide_of(data: bytes, index: int = 0) -> str:
    return sorted(n for n in names(data) if n.startswith("ppt/slides/slide"))[index]


def _chart_parts(data: bytes, slide: str = SLIDE) -> list[str]:
    """The chart parts the ``cx:chart`` elements of ``slide`` lead to; checks they are there."""
    rels_part = f"ppt/slides/_rels/{posixpath.basename(slide)}.rels"
    by_id = {rel.get("Id"): rel for rel in part(data, rels_part)}
    found = []
    for chart in part(data, slide).iterfind(_CHART):
        rel = by_id[chart.get(_RID)]
        assert rel.get("Type") == REL_CHART_EX and rel.get("TargetMode") is None
        target = posixpath.normpath(posixpath.join("ppt/slides", rel.get("Target")))
        assert target in names(data)
        found.append(target)
    return found


def _picture(pres: Presentation) -> Shape:
    (shape,) = [s for s in pres.slides[0].shapes if s.alt_content is not None]
    return shape


def test_the_chart_is_still_there_after_another_edit() -> None:
    before, after, data = edited(DECK)
    for xml in (before, after):
        assert len(xml.findall(f".//{{{NS_MC}}}AlternateContent")) == 1
        assert len(xml.findall(_CHART)) == 1
    assert _chart_parts(data) == ["ppt/charts/chartEx1.xml"]
    with zipfile.ZipFile(fixture(DECK)) as old, zipfile.ZipFile(io.BytesIO(data)) as new:
        for name in ("ppt/charts/chartEx1.xml", "ppt/charts/_rels/chartEx1.xml.rels"):
            assert new.read(name) == old.read(name)
        assert len(new.namelist()) == len(set(new.namelist()))


def test_the_chart_survives_a_second_save() -> None:
    pres = load(DECK)
    add_textbox(pres)
    again = read_pptx(io.BytesIO(save(pres)))
    assert _picture(again).alt_content.parts is not None
    again.slides[0].shapes[-1].x += 5
    assert _chart_parts(save(again)) == ["ppt/charts/chartEx1.xml"]


def test_the_fallback_picture_is_shown() -> None:
    shape = _picture(load(DECK))
    assert shape.type == "image"
    assert shape.media_item is not None and shape.media_item.poster_bytes


def test_a_slide_copied_in_the_deck_gets_a_chart_of_its_own() -> None:
    pres = load(DECK)
    other = copy.deepcopy(pres.slides[0])
    other.id = "copy"
    other._original_state = None
    pres.slides.append(other)
    data = save(pres)
    charts = [chart for i in range(2) for chart in _chart_parts(data, _slide_of(data, i))]
    assert len(charts) == len(set(charts)) == 2
    copied = next(chart for chart in charts if chart != "ppt/charts/chartEx1.xml")
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        assert zf.read(copied) == zf.read("ppt/charts/chartEx1.xml")
        assert b"chartex+xml" in zf.read("[Content_Types].xml").split(copied.encode())[1][:120]


def test_a_chart_of_another_deck_brings_its_parts_along() -> None:
    target = load("tdf112209")
    target.slides[0].shapes.append(copy.deepcopy(_picture(load(DECK))))
    source = _picture(load(DECK)).alt_content
    target.slides[0].shapes[-1].alt_content.rels = {}  # its picture is not in this deck
    xml = ET.fromstring(source.xml)
    for fallback in xml.findall(f"{{{NS_MC}}}Fallback"):
        xml.remove(fallback)
    target.slides[0].shapes[-1].alt_content.xml = ET.tostring(xml, encoding="unicode")
    (chart,) = _chart_parts(save(target))
    assert chart.startswith("ppt/charts/chartEx1")


def test_an_edited_picture_is_written_from_the_model() -> None:
    pres = load(DECK)
    _picture(pres).x += 20
    slide = part(save(pres))
    assert slide.find(_CHART) is None
    assert slide.find(".//p:pic", NS) is not None


@pytest.mark.parametrize(
    "change",
    [
        lambda rels: rels.replace(b"../charts/chartEx1.xml", b"../charts/missing.xml"),
        lambda rels: rels.replace(
            b'Target="../charts/chartEx1.xml"',
            b'Target="https://example.com/chart" TargetMode="External"',
        ),
    ],
)
def test_a_chart_that_is_not_in_the_file_is_not_kept(change) -> None:
    pres = read_pptx(io.BytesIO(with_parts(fixture(DECK), {RELS: change})))
    assert all(shape.alt_content is None for shape in pres.slides[0].shapes)
    add_textbox(pres)
    assert part(save(pres)).find(".//p:pic", NS) is not None
