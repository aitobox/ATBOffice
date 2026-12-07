# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Lossless PPTX round-trip keeps charts, media, notes, masters and comments (issue #500)."""

from __future__ import annotations

import io
import zipfile

from atboffice.modules.presentation.chart.model import ChartData
from atboffice.modules.presentation.io import read_pptx, write_pptx
from atboffice.modules.presentation.models.comment import Comment
from atboffice.modules.presentation.models.media_item import MediaItem
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.shape import Fill, Shape
from atboffice.modules.presentation.models.slide import Slide

PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06"
    b"\x00\x00\x00\x1f\x15c4\x00\x00\x00\nIDATx\x9cc\x00\x01\x00\x00\x05\x00\x01"
    b"\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)
MP4 = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00isommp42PAYLOAD_500"


def _source() -> bytes:
    pres = Presentation.create_new(title="t", empty=True)
    s1 = Slide(id="s1", layout="blank")
    s1.add_shape(
        Shape(
            id="c1",
            type="chart",
            x=40,
            y=40,
            w=300,
            h=200,
            chart=ChartData.create_sample("col").to_dict(),
        )
    )
    s1.add_shape(
        Shape(
            id="v1",
            type="image",
            x=360,
            y=40,
            w=200,
            h=120,
            media="ppt/media/poster.png",
            media_item=MediaItem(
                media_type="video",
                media_path="ppt/media/clip.mp4",
                content_type="video/mp4",
                media_bytes=MP4,
                poster_path="ppt/media/poster.png",
                poster_bytes=PNG,
            ),
        )
    )
    s1.notes = "original notes"
    author = pres.get_or_create_author("Ann")
    s1.comments.append(Comment(id="cm1", author_id=author.id, text="hi"))
    pres.slides.append(s1)
    s2 = Slide(id="s2", layout="blank")
    pres.slides.append(s2)
    return write_pptx(pres)


def _edit_first_slide(pres: Presentation) -> None:
    pres.slides[0].add_shape(Shape(id="new", type="rect", x=10, y=10, w=20, h=20))


def _zip(data: bytes) -> zipfile.ZipFile:
    return zipfile.ZipFile(io.BytesIO(data))


def test_charts_and_media_survive_edit_and_lossless_save() -> None:
    pres = read_pptx(_source())
    assert pres.props.get("_source_package") is not None
    _edit_first_slide(pres)
    out = write_pptx(pres)

    with _zip(out) as zf:
        names = zf.namelist()
        assert all(zf.getinfo(n).file_size > 0 for n in names if n.startswith("ppt/media/"))
        assert any(n.endswith(".mp4") and zf.read(n) == MP4 for n in names)
        slide_xml = zf.read("ppt/slides/slide1.xml").decode()
        assert "c:chart" in slide_xml
        assert "p:videoFile" in slide_xml

    again = read_pptx(out)
    shapes = {s.id: s for s in again.slides[0].shapes}
    charts = [s for s in again.slides[0].shapes if s.is_chart]
    assert charts and charts[0].chart
    videos = [s for s in shapes.values() if s.media_item is not None]
    assert videos and videos[0].media_item.media_bytes == MP4


def test_notes_edits_persist_on_opened_file() -> None:
    pres = read_pptx(_source())
    pres.slides[0].notes = "edited notes"
    pres.slides[1].notes = "brand new notes"
    again = read_pptx(write_pptx(pres))
    assert again.slides[0].notes == "edited notes"
    assert again.slides[1].notes == "brand new notes"

    again.slides[0].notes = ""
    third = read_pptx(write_pptx(again))
    assert third.slides[0].notes == ""
    assert third.slides[1].notes == "brand new notes"


def test_deleting_all_comments_removes_part_and_relationship() -> None:
    pres = read_pptx(_source())
    assert pres.slides[0].comments
    pres.slides[0].comments.clear()
    out = write_pptx(pres)
    with _zip(out) as zf:
        rels = zf.read("ppt/slides/_rels/slide1.xml.rels").decode()
        assert "relationships/comments" not in rels
        assert not [n for n in zf.namelist() if n.startswith("ppt/comments/")]
    assert read_pptx(out).slides[0].comments == []


def test_theme_master_and_show_settings_persist_on_opened_file() -> None:
    pres = read_pptx(_source())
    design = pres.get_design_for_slide(pres.slides[0])
    design.colors.accent1 = "#123456"
    design.fonts["major"] = "Georgia"
    design.bg = Fill.solid("#ABCDEF")
    pres.show.loop = True
    pres.show.kiosk = True
    pres.show.from_slide, pres.show.to_slide = 1, 2

    again = read_pptx(write_pptx(pres))
    d2 = again.get_design_for_slide(again.slides[0])
    assert d2.colors.accent1.upper() == "#123456"
    assert d2.fonts["major"] == "Georgia"
    assert d2.bg.type == "solid" and d2.bg.color.upper().lstrip("#") == "ABCDEF"
    assert again.show.loop and again.show.kiosk
    assert (again.show.from_slide, again.show.to_slide) == (1, 2)
