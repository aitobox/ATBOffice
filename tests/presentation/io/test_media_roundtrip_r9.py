# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1039: a slide with a video is saved so that PowerPoint opens it again."""

from __future__ import annotations

import pytest

from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.models.shape import PlaceholderInfo
from atboffice.vfs import etree as ET
from tests.presentation.pptx_r9_helpers import NS, SLIDE, add_textbox, edited, load, part, save

R = f"{{{NS['r']}}}"
DECK = "video-loop"


@pytest.fixture(scope="module")
def slides():
    return edited(DECK)


def test_the_media_action_is_not_in_the_relationships_namespace(slides) -> None:
    link = slides[1].find(".//p:pic/p:nvPicPr/p:cNvPr/a:hlinkClick", NS)
    assert dict(link.attrib) == {f"{R}id": "", "action": "ppaction://media"}
    assert slides[1].find(".//p:cNvPr/p:extLst", NS) is None


def test_the_video_and_its_extension_are_in_nv_pr(slides) -> None:
    before, after, _data = slides
    path = ".//p:pic/p:nvPicPr/p:nvPr"
    assert ET.tostring(after.find(path, NS)) == ET.tostring(before.find(path, NS))
    assert [ET.QName(el).localname for el in after.find(path, NS)] == ["videoFile", "extLst"]


def test_the_poster_keeps_its_crop(slides) -> None:
    crop = slides[1].find(".//p:pic/p:blipFill/a:srcRect", NS)
    assert dict(crop.attrib) == {"l": "25000", "r": "25000"}


def test_the_media_calls_stay_and_follow_the_shape_id(slides) -> None:
    before, after, _data = slides
    video = after.find(".//p:pic/p:nvPicPr/p:cNvPr", NS).get("id")
    targets = [el.get("spid") for el in after.iterfind(".//p:timing//p:spTgt", NS)]
    assert targets == [video] * len(before.findall(".//p:timing//p:spTgt", NS))
    calls = [el.get("cmd") for el in after.iterfind(".//p:timing//p:cmd", NS)]
    assert calls == ["playFrom(0.0)", "togglePause"]


def test_the_saved_video_reads_back(slides) -> None:
    item = read_pptx(slides[2]).slides[0].shapes[0].media_item
    assert item.is_video and item.media_bytes
    assert item.playback.loop


def test_changed_playback_is_written_anew() -> None:
    pres = load(DECK)
    pres.slides[0].shapes[0].media_item.playback.loop = False
    after = part(save(pres))
    assert after.find(".//p:video//p:cTn", NS).get("repeatCount") is None
    assert after.find(".//p:timing//p:cmd", NS) is None


def test_timing_of_a_deleted_video_goes_with_it() -> None:
    pres = load(DECK)
    del pres.slides[0].shapes[0]
    add_textbox(pres)
    assert part(save(pres)).find(".//p:timing//p:spTgt", NS) is None


def test_p14_media_alone_is_read_from_both_places() -> None:
    import io
    import zipfile

    from tests.presentation.pptx_r9_helpers import fixture

    media = (
        '<p:extLst><p:ext uri="{DAA4B4D4-6D71-4841-9C94-3DE7FCFB9230}"><p14:media '
        'xmlns:p14="http://schemas.microsoft.com/office/powerpoint/2010/main" r:embed="rId1"/>'
        "</p:ext></p:extLst>"
    )
    for holder in ("nvPr", "cNvPr"):
        out = io.BytesIO()
        with zipfile.ZipFile(fixture(DECK)) as src, zipfile.ZipFile(out, "w") as dst:
            for name in src.namelist():
                data = src.read(name)
                if name == SLIDE:
                    root = ET.fromstring(data)
                    nv_pr = root.find(".//p:pic/p:nvPicPr/p:nvPr", NS)
                    for child in list(nv_pr):
                        nv_pr.remove(child)
                    ext = ET.fromstring(f'<x xmlns:p="{NS["p"]}" xmlns:r="{NS["r"]}">{media}</x>')
                    root.find(f".//p:pic/p:nvPicPr/p:{holder}", NS).append(ext[0])
                    data = ET.tostring(root)
                dst.writestr(name, data)
        item = read_pptx(out.getvalue()).slides[0].shapes[0].media_item
        assert item.is_video, holder


def test_a_video_in_a_placeholder_keeps_the_schema_order() -> None:
    pres = load(DECK)
    pres.slides[0].shapes[0].placeholder = PlaceholderInfo(type="obj", idx=1)
    nv_pr = part(save(pres)).find(".//p:pic/p:nvPicPr/p:nvPr", NS)
    assert [ET.QName(el).localname for el in nv_pr] == ["ph", "videoFile", "extLst"]
